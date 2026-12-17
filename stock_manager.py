"""Backup stock: YouTube par pehle se PRIVATE upload videos, jo khali schedule time par public hote hain.

  python stock_manager.py fill        khali time me stock video lagao
  python stock_manager.py need        kitne naye stock video banane hain (sirf number)
  python stock_manager.py next-topic  agla topic (stock_topics.txt se)

Har stock video ki ek file stock/<videoId>.json hoti hai.
"""
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

import yt_schedule

STOCK_DIR = Path("stock")
TOPICS_FILE = Path("stock_topics.txt")
HISTORY_FILE = Path("stock_topic_history.txt")
TARGET = int(os.environ.get("STOCK_TARGET") or 9)
MAX_AGE_DAYS = 15
# slot se itna pehle tak naya video nahi aaya to stock lagao
LEAD = timedelta(minutes=int(os.environ.get("STOCK_LEAD_MINUTES") or 90))
LATE_LIMIT = timedelta(hours=6)     # GitHub cron late chale to itni der tak turant public karo
MANAGE_SCOPES = {
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
}


def send_telegram(message):
    print(message, file=sys.stderr)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat, "text": message[:4000]}, timeout=15)
        except Exception as e:
            print(f"Telegram error: {e}", file=sys.stderr)


def items(today=None):
    """Taaza stock, sabse purana pehle. 15 din se purane video publish nahi hote."""
    today = today or datetime.now(yt_schedule.IST).date()
    found = []
    for f in STOCK_DIR.glob("*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        data["file"] = f
        if (today - date.fromisoformat(data["added"])).days <= MAX_AGE_DAYS:
            found.append(data)
    return sorted(found, key=lambda d: (d["added"], d["file"].stat().st_mtime))


def add(video_id, title, topic):
    STOCK_DIR.mkdir(exist_ok=True)
    today = datetime.now(yt_schedule.IST).date().isoformat()
    (STOCK_DIR / f"{video_id}.json").write_text(
        json.dumps({"id": video_id, "title": title, "topic": topic, "added": today}, ensure_ascii=False),
        encoding="utf-8")


def expire_old():
    fresh = {d["file"] for d in items()}
    for f in STOCK_DIR.glob("*.json"):
        if f not in fresh:
            title = json.loads(f.read_text(encoding="utf-8")).get("title", f.stem)
            f.unlink()
            send_telegram(f"🗑️ Stock video 15 din se purana, publish nahi hoga (Studio me private hi rahega):\n{title}")


def youtube_service():
    """Video ko public karne ke liye token me 'youtube' permission chahiye."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file("token.json")
    try:
        creds.refresh(Request())
    except Exception as e:
        send_telegram(f"❌ Stock band hai: YouTube token kaam nahi kar raha.\n{e}")
        return None
    info = requests.get("https://oauth2.googleapis.com/tokeninfo",
                        params={"access_token": creds.token}, timeout=15).json()
    if not MANAGE_SCOPES & set(info.get("scope", "").split()):
        send_telegram("❌ Stock band hai: YOUTUBE_TOKEN me video ko public karne ki permission nahi hai.\n"
                      "get_token.py chalakar naya token banayein aur GitHub secret YOUTUBE_TOKEN me daalein.")
        return None
    return build("youtube", "v3", credentials=creds)


def due_slots(now, have):
    """Woh time jinme abhi stock video lagana hai."""
    times = [t.strip() for t in os.environ.get("YT_SCHEDULE_TIMES", "").split(",") if t.strip()]
    rotate = os.environ.get("STOCK_ROTATE_SLOT", "").strip()
    due = []
    for day_offset in (-1, 0, 1):
        day = now.date() + timedelta(days=day_offset)
        for text in times:
            t = datetime.strptime(text, "%H:%M")
            slot = datetime(day.year, day.month, day.day, t.hour, t.minute, tzinfo=yt_schedule.IST)
            if (yt_schedule.SLOT_DIR / yt_schedule._name("long", slot)).exists():
                continue
            if now - LATE_LIMIT <= slot <= now + LEAD:
                due.append(slot)
            # Rotation: stock poora ho to aaj ka ek time sabse purane stock video ka hai
            elif text == rotate and have >= TARGET and day == now.date() and slot > now:
                due.append(slot)
    return sorted(due)


def publish(youtube, item, slot, now):
    status = {"selfDeclaredMadeForKids": False}
    if slot > now + timedelta(minutes=5):
        status.update(privacyStatus="private", publishAt=yt_schedule.rfc3339(slot))
    else:
        status["privacyStatus"] = "public"
    youtube.videos().update(part="status", body={"id": item["id"], "status": status}).execute()


def fill(youtube=None, now=None):
    now = now or datetime.now(yt_schedule.IST)
    expire_old()
    stock = items()
    slots = due_slots(now, len(stock))
    if not slots:
        print("Koi khali time nahi, kuch nahi karna.")
        return
    if not stock:
        print("Stock khali hai.")
        return
    youtube = youtube or youtube_service()
    if not youtube:
        return
    for slot in slots:
        while stock:
            item = stock.pop(0)
            try:
                publish(youtube, item, slot, now)
            except Exception as e:
                if getattr(getattr(e, "resp", None), "status", 0) == 404:
                    item["file"].unlink()  # Studio se delete ho chuka, agla lo
                    continue
                send_telegram(f"❌ Stock video public nahi ho paya:\n{item['title']}\n{e}")
                return
            item["file"].unlink()
            yt_schedule.mark_used("long", slot, now=now)
            send_telegram(f"📦 Stock video lagaya ({yt_schedule.label(slot)}):\n{item['title']}\n"
                          f"https://youtu.be/{item['id']}\nBacha stock: {len(items())}/{TARGET}")
            break


def need():
    return max(0, TARGET - len(items()))


def next_topic():
    """Sabse purana (ya kabhi use na hua) topic, jo abhi stock me nahi hai."""
    topics = [t.strip() for t in TOPICS_FILE.read_text(encoding="utf-8").splitlines()
              if t.strip() and not t.startswith("#")]
    history = HISTORY_FILE.read_text(encoding="utf-8").splitlines() if HISTORY_FILE.exists() else []
    in_stock = {d.get("topic") for d in items()}
    free = [t for t in topics if t not in in_stock]
    if not free:
        return ""
    last = {t: i for i, t in enumerate(history)}
    return min(free, key=lambda t: (last.get(t, -1), topics.index(t)))


def mark_topic(topic):
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(topic + "\n")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "fill"
    if command == "fill":
        fill()
    elif command == "need":
        print(need() if youtube_service() else 0)
    elif command == "next-topic":
        print(next_topic())
    else:
        sys.exit(f"Unknown command: {command}")
