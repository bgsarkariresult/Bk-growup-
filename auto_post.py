#!/usr/bin/env python3
"""Reel ke liye site ki sabse nayi post chunta hai, jiski reel abhi nahi bani.

  python auto_post.py pick [url]   url diya ho to wahi, warna khud chune (GITHUB_OUTPUT me post_url)
  python auto_post.py alert      jiski aakhri tareekh paas ho (post_url aur last_date)
  python auto_post.py done <url>   reel ban gayi
  python auto_post.py fail <url>   reel nahi bani (MAX_FAILS ke baad chhod do)
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import last_date

JOBS_URL = "https://raw.githubusercontent.com/bgsarkariresult/bgsarkariresult/main/data/jobs.json"
SITE_PREFIX = "https://bgsarkariresult.github.io/bgsarkariresult/jobs/"
HISTORY_FILE = Path("reel_history.json")
MAX_AGE_DAYS = 3  # isse purani post ki reel nahi
MAX_FAILS = 2
IST = timezone(timedelta(hours=5, minutes=30))


def load():
    if not HISTORY_FILE.exists():
        return {}
    return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))


def mark(url, ok):
    history = load()
    if os.environ.get("ALERT_DATE", "").strip():  # reminder reel ka alag record
        url = f"alert:{url}"
    history[url] = "done" if ok else (history.get(url) if isinstance(history.get(url), int) else 0) + 1
    HISTORY_FILE.write_text(json.dumps(history, indent=1) + "\n", encoding="utf-8")


def expired(post, today):
    """Sirf vacancy post: aakhri tareekh nikal chuki ho to reel bekaar hai."""
    if post.get("category") != "Latest Jobs":
        return False
    words = str(post.get("last_date", "")).split()[:3]
    try:
        return datetime.strptime(" ".join(words), "%d %B %Y").date() < today
    except ValueError:
        return False


def pick(posts, history, today):
    oldest = (today - timedelta(days=MAX_AGE_DAYS)).isoformat()
    fresh = []
    for post in posts:
        url = str(post.get("page_url", ""))
        state = history.get(url, 0)
        if (url.startswith(SITE_PREFIX) and str(post.get("post_date", "")) >= oldest
                and state != "done" and state < MAX_FAILS and not expired(post, today)):
            fresh.append(post)
    # sort stable hai: ek hi din ki posts me file ka kram (nayi pehle) bana rehta hai
    fresh.sort(key=lambda p: str(p["post_date"]), reverse=True)
    return fresh[0]["page_url"] if fresh else ""


def main():
    command = sys.argv[1]
    url = sys.argv[2].strip() if len(sys.argv) > 2 else ""
    if command in ("done", "fail"):
        mark(url, command == "done")
        return
    date = ""
    if command not in ("pick", "alert"):
        sys.exit(f"Unknown command: {command}")
    if command == "alert":
        with urllib.request.urlopen(JOBS_URL, timeout=30) as r:
            url, date = last_date.pick(json.load(r), load(), datetime.now(IST).date(), SITE_PREFIX)
    elif not url:
        with urllib.request.urlopen(JOBS_URL, timeout=30) as r:
            url = pick(json.load(r), load(), datetime.now(IST).date())
    print(f"Chuna: {url}" if url else "Koi nayi post nahi jiski reel baaki ho.")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write(f"post_url={url}\nlast_date={date}\n")


if __name__ == "__main__":
    main()
