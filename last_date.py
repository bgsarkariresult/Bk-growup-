"""आखिरी तारीख वाली reminder reel: कौन-सी पोस्ट, और title/script में क्या जोड़ना है।"""
import re
from datetime import datetime, timedelta

MONTHS = ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")
DAYS_BEFORE = (2, 3)  # video अगले YouTube slot पर जाता है, इसलिए आख़िरी दिन पर अलर्ट नहीं
BODY_WORDS = 80  # शुरू की सूचना जुड़ने पर भी reel 59 सेकंड में रहे


def parse(text):
    """'30 December 2026 (5 PM)' या '31-01-2027' से date; न समझ आए तो None."""
    words = " ".join(str(text).split()[:3]).rstrip(".,")
    for value, fmt in ((words, "%d %B %Y"), (words.split(" ")[0] if words else "", "%d-%m-%Y")):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def pick(posts, history, today, site_prefix):
    """(url, तारीख) सबसे पास वाली; न हो तो ('', '')."""
    wanted = {today + timedelta(days=n) for n in DAYS_BEFORE}
    due = []
    for post in posts:
        url = str(post.get("page_url", ""))
        date = parse(post.get("last_date", ""))
        state = history.get(f"alert:{url}", 0)
        if (post.get("category") == "Latest Jobs" and url.startswith(site_prefix)
                and date in wanted and state != "done" and state < 2):
            due.append((date, url))
    if not due:
        return "", ""
    date, url = min(due, key=lambda x: x[0])
    return url, date.isoformat()


def hindi_date(iso):
    date = datetime.strptime(iso, "%Y-%m-%d")
    return f"{date.day} {MONTHS[date.month - 1]}"


def apply(title, script, iso, cta, trim):
    """'N दिन बाकी' नहीं लिखते: video बाद के slot पर जाता है, पक्की तारीख ही सही रहती है।"""
    when = hindi_date(iso)
    title = re.sub(r"(?i)\s*#shorts\b", "", title).strip()
    head = f"⏰ आखिरी तारीख {when} : "
    title = f"{head}{title[:100 - len(head) - 8].rstrip()} #Shorts"
    has_cta = script.endswith(cta)
    body = script[:-len(cta)].strip() if has_cta else script
    body = f"ध्यान दीजिए! इस भर्ती का फ़ॉर्म भरने की आखिरी तारीख {when} है। {trim(body, BODY_WORDS)}"
    return title, f"{body} {cta}" if has_cta else body
