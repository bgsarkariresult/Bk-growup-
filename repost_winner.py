"""जो Short अच्छा चला, उसकी reel Buffer (Instagram/Facebook) पर एक बार और डालो।

रील Release में 7 दिन ही रहती है, इसलिए 2-6 दिन पुराने वीडियो ही देखते हैं।
REPOST_MIN_VIEWS (डिफ़ॉल्ट 100) से कम views वाला कभी दोबारा नहीं जाता।
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import buffer_uploader as buffer
import title_doctor

STATE_FILE = Path("repost_state.json")
TITLES_FILE = Path("title_state.json")
SHORTS_TOKEN = Path("token_shorts.json")
MIN_AGE, MAX_AGE = timedelta(days=2), timedelta(days=6)
MIN_VIEWS = 100


def key(title):
    """emoji, space, #Shorts के फ़र्क को छोड़कर title का मिलान।"""
    text = re.sub(r"(?i)#shorts", "", title)
    return "".join(c for c in text.casefold() if c.isalnum() or "\u0900" <= c <= "\u097f")[:70]


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def winners(videos, done, now, minimum):
    """ज़्यादा views वाले पहले।"""
    out = []
    for video in videos:
        age = now - title_doctor.parse_time(video["snippet"]["publishedAt"])
        views = title_doctor.views_of(video)
        if (video["status"].get("privacyStatus") == "public" and video["id"] not in done
                and MIN_AGE <= age < MAX_AGE and views is not None and views >= minimum):
            out.append((views, video))
    return [v for _, v in sorted(out, key=lambda x: -x[0])]


def find_reel(video, titles, captions):
    """captions: {reel का नाम: caption}. वीडियो का मौजूदा या पुराना title caption की पहली पंक्ति से मिले।"""
    record = titles.get(video["id"], {})
    names = [video["snippet"]["title"], record.get("old_title", "")] + record.get("history", [])
    wanted = {key(n) for n in names if len(key(n)) >= 15}
    for name, caption in captions.items():
        if caption.strip() and key(caption.strip().splitlines()[0]) in wanted:
            return name
    return None


def main():
    cfg = buffer._cfg()
    if not cfg["api_key"]:
        print("BUFFER_API_KEY नहीं है")
        return
    youtube = title_doctor.youtube_client()
    if youtube is None:
        print("YouTube token में पढ़ने की अनुमति नहीं")
        return
    minimum = int(os.environ.get("REPOST_MIN_VIEWS") or MIN_VIEWS)
    state = load(STATE_FILE)
    videos = title_doctor.recent_videos(youtube)
    # Shorts वाला 2nd channel (YT_TOKEN_1)
    if SHORTS_TOKEN.exists() and SHORTS_TOKEN.stat().st_size:
        try:
            second = title_doctor.youtube_client(str(SHORTS_TOKEN))
            if second:
                videos += title_doctor.recent_videos(second)
        except Exception as e:  # noqa: BLE001
            print("2nd channel नहीं पढ़ पाया:", type(e).__name__)
    videos = list({v["id"]: v for v in videos}.values())
    best = winners(videos, state, datetime.now(timezone.utc), minimum)
    if not best:
        print(f"{minimum}+ views वाला कोई नया वीडियो नहीं")
        return
    release = buffer.get_release(cfg["repo"], cfg["gh_token"])
    assets = buffer.list_assets(cfg["repo"], cfg["gh_token"], release["id"])
    captions = {}
    for name, asset in assets.items():
        if name.endswith(".txt") and name[:-4] + ".mp4" in assets:
            r = requests.get(asset["browser_download_url"], timeout=60)
            if r.ok:
                r.encoding = "utf-8"
                captions[name[:-4] + ".mp4"] = r.text
    for video in best:
        reel = find_reel(video, load(TITLES_FILE), captions)
        if not reel:
            continue
        url = assets[reel]["browser_download_url"]
        sent = []
        for channel_id, service, label in buffer.pick_channels(cfg):
            ok, info = buffer.create_post(cfg["api_key"], cfg["mode"], channel_id, url,
                                          "🔥 सबसे ज़्यादा देखा गया\n" + captions[reel].strip(), service)
            if ok:
                sent.append(label)
            else:
                print(f"❌ Buffer post fail ({label}): {info}")
        if sent:  # कहीं भी गई हो तो दोबारा नहीं, वरना वही reel दो बार जाएगी
            state[video["id"]] = {"reel": reel, "at": datetime.now(timezone.utc).isoformat()}
            STATE_FILE.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
            buffer.send_telegram(f"🔁 अच्छा चला वीडियो दोबारा डाला ({', '.join(sent)}):\n"
                                 f"{video['snippet']['title']}")
        return  # दिन में एक ही
    print("मिलती reel Release में नहीं मिली")


if __name__ == "__main__":
    main()
