import os
import re
import json
import time
import asyncio
import requests
import last_date
import subprocess
import textwrap
from bs4 import BeautifulSoup
from g4f.client import Client
import edge_tts
import kokoro_voice
import yt_schedule
import stock_manager
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ==========================================
# PATCH: Fix moviepy ANTIALIAS issue for Pillow 10.0.0+
# ==========================================
if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

from moviepy.editor import ImageClip, AudioFileClip, VideoFileClip
from moviepy.video.fx import resize
from playwright.sync_api import sync_playwright

# Google API Imports
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# ==========================================
# 1. Configuration & Setup
# ==========================================
client = Client()
SCOPES = ['https://www.googleapis.com/auth/youtube.upload']
MAX_CHUNK_CHARACTERS = 1000
MAX_RETRIES = 3

# ==========================================
# CTA (Call To Action) — Form fill service (sirf Apply/Vacancy posts par)
# Number badalna ho to yaha CTA_NUMBER badlo (ya GitHub me CTA_WHATSAPP_NUMBER env var do)
# ==========================================
CTA_NUMBER = os.environ.get("CTA_WHATSAPP_NUMBER", "").strip() or "9399655537"
# Awaaz me bolne wali line (number nahi bolte — TTS ank galat bolta hai, number screen par dikhta hai)
CTA_SPOKEN = "अगर ये फॉर्म आपको भरवाना है, तो स्क्रीन पर दिख रहे व्हाट्सऐप नंबर पर मैसेज कर दीजिए, हम आपका फॉर्म भर देंगे।"
CTA_BAR_TEXT = "फॉर्म भरवाने के लिए WhatsApp करें"
CTA_DESCRIPTION = f"📲 फॉर्म भरवाने के लिए WhatsApp करें: {CTA_NUMBER}"

LONG_VIDEO_MAX_SECONDS = 420   # script lambi ho to aakhri CTA kat na jaye
LONG_CTA_SECONDS = 10          # lambi video me aakhri itne second CTA patti dikhegi
SHORTS_MAX_SECONDS = 59        # Shorts hamesha 1 minute se kam
SHORTS_CTA_SECONDS = 7         # Shorts me aakhri itne second CTA patti dikhegi
SHORTS_VOICE_SPEED = 1.25      # Shorts/Reel ki awaaz itni guna tez (1.0 = normal)
LONG_VOICE_SPEED = 1.1         # lambi video ki awaaz ki speed
SHORTS_MAX_WORDS = 100         # CTA se pehle ki script; SHORTS_MAX_SECONDS ke andar rehna chahiye
SHORTS_MAX_WORDS_NO_CTA = 120  # jab CTA nahi hota (Result/Admit Card) tab script thodi lambi, SHORTS_MAX_SECONDS ke andar
CTA_CONTENT_TYPES = ('vacancy',)  # WhatsApp CTA sirf Apply/Vacancy post par — Result/Admit Card par nahi


def get_youtube_service(queue='long'):
    """YouTube API OAuth Authentication Setup with Error Handling"""
    creds = None
    token_file, client_file = 'token.json', 'client_secrets.json'
    if queue == 'shorts':
        # Shorts 2nd channel par: workflow YT_TOKEN_1 / YT_CLIENT_1 se ye files banata hai.
        if os.path.exists('token_shorts.json') and os.path.getsize('token_shorts.json'):
            token_file = 'token_shorts.json'
            if os.path.exists('client_secrets_shorts.json') and os.path.getsize('client_secrets_shorts.json'):
                client_file = 'client_secrets_shorts.json'
        else:
            send_telegram("⚠️ YT_TOKEN_1 secret nahi mila, Shorts purane channel par ja rahi hai.")
   
    try:
        if os.path.exists(token_file):
            creds = Credentials.from_authorized_user_file(token_file, SCOPES)
           
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not os.path.exists(client_file):
                    print("❌ Error: 'client_secrets.json' file missing in folder.")
                    return None
                flow = InstalledAppFlow.from_client_secrets_file(client_file, SCOPES)
                creds = flow.run_local_server(port=0)
               
            with open(token_file, 'w') as token:
                token.write(creds.to_json())
               
        return build('youtube', 'v3', credentials=creds)
    except Exception as e:
        print(f"⚠️ YouTube Auth Error: {e}")
        return None


# ==========================================
# 2. Content Type Detection
# ==========================================
def detect_content_type(title, content):
    content_lower = content.lower()
    title_lower = title.lower()
   
    result_keywords = ['result', 'रिजल्ट', 'नतीजा', 'cut off', 'कट ऑफ', 'score', 'स्कोर']
    admit_keywords = ['admit card', 'एडमिट कार्ड', 'hall ticket', 'हॉल टिकट', 'call letter', 'कॉल लेटर']
    vacancy_keywords = ['vacancy', 'वैकेंसी', 'notification', 'नोटिफिकेशन', 'apply', 'आवेदन', 'recruitment', 'भर्ती']
   
    title_score = {'result': 0, 'admit': 0, 'vacancy': 0}
    content_score = {'result': 0, 'admit': 0, 'vacancy': 0}
   
    for kw in result_keywords:
        if kw in title_lower: title_score['result'] += 2
        if kw in content_lower: content_score['result'] += 1
           
    for kw in admit_keywords:
        if kw in title_lower: title_score['admit'] += 2
        if kw in content_lower: content_score['admit'] += 1
           
    for kw in vacancy_keywords:
        if kw in title_lower: title_score['vacancy'] += 2
        if kw in content_lower: content_score['vacancy'] += 1
   
    total_score = {
        'result': title_score['result'] + content_score['result'],
        'admit': title_score['admit'] + content_score['admit'],
        'vacancy': title_score['vacancy'] + content_score['vacancy']
    }
   
    max_type = max(total_score, key=total_score.get)
   
    if total_score[max_type] < 2:
        date_pattern = r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}'
        if re.search(date_pattern, content):
            if 'available' in content_lower or 'जारी' in content:
                return 'result'
            else:
                return 'admit'
        else:
            return 'vacancy'
   
    return max_type


# ==========================================
# 3. Robust Blogger Post Scraper
# ==========================================
def extract_blogger_content(url):
    print(f"🔍 Scraping content from: {url}")
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36'
    }
    html_content = None
    for attempt in range(1, 3):
        try:
            response = requests.get(url, headers=headers, timeout=15)
            response.raise_for_status()
            html_content = response.text
            break
        except Exception as e:
            print(f"⚠️ Requests attempt {attempt} failed: {e}")
            time.sleep(2)
    if not html_content:
        print("🌐 Switching to Playwright headless scraper for rendering...")
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                html_content = page.content()
                browser.close()
        except Exception as e:
            print(f"❌ Playwright Fallback also failed: {e}")
    if not html_content:
        print("❌ Could not fetch webpage HTML.")
        return None, None
    try:
        soup = BeautifulSoup(html_content, 'html.parser')
        title_element = (
            soup.find('h1', class_='post-title') or
            soup.find('h3', class_='post-title') or
            soup.find('h1', class_='entry-title') or
            soup.find('meta', property='og:title') or
            soup.find('h1')
        )
       
        if title_element:
            if title_element.name == 'meta':
                raw_title = title_element.get('content', '').strip()
            else:
                raw_title = title_element.get_text(strip=True)
        else:
            raw_title = soup.title.string.strip() if soup.title else "Job Update"
        clean_title = re.sub(
            r'(\s*[-|:_]\s*BG_ALL_GOVT_JOB.*|\s*[-|:_]\s*BK\s*GrowUp.*|\s*[-|:_]\s*ALL\s*GOVT\s*JOB.*)',
            '',
            raw_title,
            flags=re.IGNORECASE
        ).strip()
       
        if not clean_title or len(clean_title) < 5:
            clean_title = "Govt Job Latest Notification Update"
        body = soup.find('div', class_='post-body') or soup.find('div', class_='entry-content') or soup.find('article')
        if body:
            paragraphs = [p.get_text(strip=True) for p in body.find_all(['p', 'li', 'div']) if p.get_text(strip=True)]
            content_text = "\n".join(paragraphs)
        else:
            content_text = soup.get_text(strip=True)
           
        print(f"✅ Clean Post Title Extracted: {clean_title}")
        return clean_title, content_text[:4000]
       
    except Exception as e:
        print(f"❌ Parsing Error: {e}")
        return None, None


# ==========================================
# Google GenAI Imports (Add this at top of file)
# ==========================================
from google import genai
from google.genai import types

# ==========================================
# Gemini API Keys — ab GitHub Secrets se aayenge (hardcoded nahi)
# 3 keys: 1st fail -> 2nd try, 2nd fail -> 3rd try
# ==========================================
GEMINI_API_KEYS = [
    os.environ.get("GEMINI_API_KEY_1", "").strip(),
    os.environ.get("GEMINI_API_KEY_2", "").strip(),
    os.environ.get("GEMINI_API_KEY_3", "").strip(),
]
GEMINI_API_KEYS = [k for k in GEMINI_API_KEYS if k]  # khali keys hata do
GEMINI_MODELS = [m.strip() for m in (os.environ.get("GEMINI_MODELS") or "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash").split(",") if m.strip()]

# ==========================================
# Groq — Gemini ki teeno keys fail hone par fallback
# ==========================================
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
GROQ_CLIENT = None
if GROQ_API_KEY:
    try:
        from groq import Groq
        GROQ_CLIENT = Groq(api_key=GROQ_API_KEY)
    except Exception as _e:
        print(f"⚠️ Groq client nahi bana: {_e}")
else:
    print("⚠️ GROQ_API_KEY nahi mila (Gemini fail hone par Groq fallback nahi chalega).")

# ==========================================
# Telegram Notifier — status aur error dono yaha se jaate hai
# ==========================================
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def send_telegram(message):
    """Telegram par status/error bhejta hai. Agar token/chat id set nahi hai to sirf print karega."""
    print(f"📨 {message}")
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": message[:4000]},
            timeout=15,
        )
    except Exception as e:
        print(f"⚠️ Telegram message bhejne me error: {e}")

# ==========================================
# 4. AI Generator (Gemini Primary + Fallback + g4f)
# ==========================================
def format_script_paragraphs(script):
    lines = script.split('\n')
    paragraphs = []
    current_para = []
   
    for line in lines:
        line = line.strip()
        if not line:
            if current_para:
                paragraphs.append(' '.join(current_para))
                current_para = []
            continue
       
        if line.endswith(':') or len(line) < 15:
            if current_para:
                paragraphs.append(' '.join(current_para))
                current_para = []
            paragraphs.append(line)
            continue
       
        current_para.append(line)
   
    if current_para:
        paragraphs.append(' '.join(current_para))
   
    return '\n\n'.join(paragraphs)


def generate_youtube_assets(title, content, max_retries=3, prompt_override=None):
    print("🤖 Generating High-CTR Title, Dynamic Clickbait Script & SEO Assets...")
    content_type = detect_content_type(title, content)
    print(f"📊 Detected Content Type: {content_type.upper()}")
    shorts_words = "85 to 95" if content_type in CTA_CONTENT_TYPES else "105 to 115"  # CTA jodne par ~22 shabd aur jud jaate hain
   
    type_prompts = {
        'result': "CRITICAL: RESULT ANNOUNCEMENT - Focus on urgency, shock, cut-off shock, and direct score check.",
        'admit': "CRITICAL: ADMIT CARD RELEASED - Focus on exam date urgency, hall ticket release, and last-minute tips.",
        'vacancy': "CRITICAL: NEW BIG VACANCY - Focus on huge seats, age relaxation, salary, and urgent last date."
    }
   
    prompt = f"""
    You are a highly energetic YouTube Creator for channel 'BK GrowUp'.
    Create viral YouTube video assets based on this Educational / Govt Job Post:
    BLOG TITLE: {title}
    BLOG CONTENT:
    {content}
   
    CONTENT TYPE: {content_type.upper()}
    {type_prompts.get(content_type, '')}

    CRITICAL SCRIPT & LANGUAGE RULES:
    1. SCRIPT LANGUAGE & TONE: Dynamic, conversational spoken Hinglish/Hindi (Youth Hindi). Avoid heavy pure Sanskritized Hindi words (like 'आयोजन', 'प्रवेश पत्र', 'सत्यापन', 'सुलभ'). Replace with natural words (Admit Card, Cutoff, Exam Date, Verification, Download, Site Link, Direct).
    2. DYNAMIC CLICKBAIT HOOK (IMPORTANT): DO NOT use a fixed repeated intro! Create a unique, high-energy, high-curiosity Hook specific to this post title and topic in the first 2 sentences. Create shock/urgency (e.g., "अरे भाई! रेलवे वालों के लिए अचानक बड़ी खबर निकल कर आ रही है...", "अगर आपने भी फॉर्म भरा था तो रुक जाओ, अभी-अभी बड़ा अपडेट आया है...").
    3. EXPLANATION STYLE: Explain everything clearly, step-by-step, in a practical tone (e.g., "स्क्रीन पर दी गई इस टेबल पर नजर डालो...", "कम से कम 2 से 3 प्रिंटआउट निकालकर रख लो...").
    4. SCRIPT LENGTH & WORD COUNT: The script MUST be 500 to 650 words long to guarantee a video length of 3 to 4 minutes when spoken.
    5. PARAGRAPHS: Write the script broken down into clear, readable paragraphs (3 to 5 sentences per paragraph).
    6. TITLES: Create 3 high-CTR, viral, clickbait Hindi/Hinglish titles with emojis. Do NOT include site header names like 'BG_ALL_GOVT_JOB' in titles.
    7. SHORTS SCRIPT: Also write a separate YouTube Shorts script of {shorts_words} words ONLY (about 35-45 seconds when spoken at 1.25x speed). Start with a shocking one-line hook, give only the most important facts (post name, key date/seats/last date), single paragraph, no greeting, NO goodbye line and NO phone/WhatsApp/contact line (the closing call-to-action is added automatically).
    8. SHORTS TITLE: One viral Hindi/Hinglish title with emojis, max 70 characters, and it MUST end with #Shorts.
    9. Do NOT write any phone number / WhatsApp / contact call-to-action at the end of the long video_script either; it is added automatically.

    OUTPUT FORMAT (Strictly valid raw JSON without markdown formatting):
    {{
      "seo_title": ["Title 1", "Title 2", "Title 3"],
      "video_script": "Full simple Hindi script in PARAGRAPHS...",
      "seo_description": "SEO description with emojis...",
      "tags": ["tag1", "tag2", "tag3"],
      "hashtags": "#hashtag1 #hashtag2 #hashtag3",
      "shorts_title": "Viral title with emojis #Shorts",
      "shorts_script": "{shorts_words} word single-paragraph Hindi shorts script"
    }}
    """

    if prompt_override:
        prompt = prompt_override

    # ---------------------------------------------------------
    # OPTION 1: Gemini API — 3 Key Fallback (key1 fail -> key2 -> key3)
    # ---------------------------------------------------------
    if not GEMINI_API_KEYS:
        send_telegram("⚠️ Koi Gemini API key set nahi hai (GEMINI_API_KEY_1/2/3). g4f fallback try kiya jayega.")

    for model, key_index, api_key in [(m, i, k) for m in GEMINI_MODELS
                                      for i, k in enumerate(GEMINI_API_KEYS, start=1)]:
        try:
            gemini_client = genai.Client(api_key=api_key)
        except Exception as e:
            print(f"⚠️ Gemini Key #{key_index} client init fail: {e}")
            continue

        for attempt in range(1, max_retries + 1):
            try:
                print(f"⚡ [Gemini Key #{key_index}] {model} Attempt {attempt}/{max_retries}...")
                response = gemini_client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.8,
                    ),
                )

                raw_text = response.text.strip()
                clean_json = re.sub(r'^```json\s*|\s*```$', '', raw_text, flags=re.MULTILINE)
                data = json.loads(clean_json)

                if data.get("video_script"):
                    data["video_script"] = format_script_paragraphs(data["video_script"])

                if data.get("video_script") and data.get("seo_title"):
                    print(f"✅ AI Package generated using Gemini Key #{key_index}!")
                    return data
            except Exception as e:
                print(f"⚠️ Gemini Key #{key_index} Attempt {attempt} failed ({e}).")
                if "429" in str(e) or "404" in str(e):   # quota ख़त्म / मॉडल बंद: तुरंत अगला
                    break
                time.sleep(2)

        # Is key ke saare retries fail ho gaye -> agli key try karo
        send_telegram(f"⚠️ Gemini Key #{key_index} ({model}) fail, agla try ho raha hai...")

    # ---------------------------------------------------------
    # OPTION 2: Groq (Gemini ki teeno keys fail hone par)
    # ---------------------------------------------------------
    if GROQ_CLIENT:
        print("🔄 Gemini failed. Switching to Groq...")
        send_telegram("🔄 Gemini fail, ab Groq try ho raha hai...")
        for g_model in GROQ_MODELS:
            for attempt in range(1, max_retries + 1):
                try:
                    print(f"🔄 Groq {g_model} Attempt {attempt}/{max_retries}...")
                    response = GROQ_CLIENT.chat.completions.create(
                        model=g_model,
                        messages=[{"role": "user", "content": prompt}],
                        temperature=0.8,
                        max_tokens=8192,
                        response_format={"type": "json_object"},
                    )
                    raw_text = response.choices[0].message.content.strip()
                    clean_json = re.sub(r'^```json\s*|\s*```$', '', raw_text, flags=re.MULTILINE)
                    data = json.loads(clean_json)

                    if data.get("video_script"):
                        data["video_script"] = format_script_paragraphs(data["video_script"])

                    if data.get("video_script") and data.get("seo_title"):
                        print(f"✅ AI Package generated using Groq ({g_model})!")
                        send_telegram(f"✅ Script Groq se ban gaya ({g_model})")
                        return data
                except Exception as e:
                    print(f"⚠️ Groq {g_model} Attempt {attempt} failed ({e}).")
                    time.sleep(2)
            print(f"➡️ Groq model {g_model} fail, agla model try...")
        send_telegram("⚠️ Groq bhi fail, ab g4f try ho raha hai...")
    else:
        print("⚠️ Groq client nahi hai. Skipping Groq...")

    # ---------------------------------------------------------
    # OPTION 3: Last Fallback - g4f Library
    # ---------------------------------------------------------
    print("🔄 Gemini + Groq failed/unavailable. Switching to [Option 3] g4f Library Fallback...")
    for attempt in range(1, max_retries + 1):
        try:
            print(f"🔄 g4f Generation Attempt {attempt}/{max_retries}...")
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.8
            )
           
            raw_text = response.choices[0].message.content.strip()
            clean_json = re.sub(r'^```json\s*|\s*```$', '', raw_text, flags=re.MULTILINE)
            data = json.loads(clean_json)
           
            if data.get("video_script"):
                data["video_script"] = format_script_paragraphs(data["video_script"])
           
            if data.get("video_script") and data.get("seo_title"):
                print(f"✅ AI Package generated successfully using g4f Fallback!")
                return data
        except Exception as e:
            print(f"⚠️ g4f Attempt {attempt} failed ({e}). Retrying...")
            time.sleep(2)
           
    print("❌ AI Generation Error: Gemini, Groq aur g4f teeno fail.")
    return None

# ==========================================
# 4b. Shorts Script Builder
# ==========================================
def trim_to_words(text, max_words):
    """Text ko max_words tak chhota karta hai; koshish karta hai ki vaakya poora ho (।!? par ruke)."""
    text = ' '.join(str(text).split())
    words = text.split(' ')
    if len(words) <= max_words:
        return text
    cut = ' '.join(words[:max_words])
    last_end = max(cut.rfind('।'), cut.rfind('!'), cut.rfind('?'), cut.rfind('.'))
    if last_end > len(cut) * 0.5:
        return cut[:last_end + 1]
    return cut.rstrip(',') + '।'


def build_shorts_assets(ai_data, selected_title, long_script, with_cta=True):
    """Shorts ka title + script (end me CTA ke saath) banata hai."""
    raw = (ai_data.get("shorts_script") or "").strip()
    if not raw:
        # Gemini/g4f ne shorts script nahi di -> lambi script ka shuruaati hissa use karo
        print("⚠️ shorts_script nahi mili, lambi script ke shuruaati hisse se Shorts ban rahi hai.")
        raw = long_script
    body = trim_to_words(raw, SHORTS_MAX_WORDS if with_cta else SHORTS_MAX_WORDS_NO_CTA)
    shorts_script = f"{body} {CTA_SPOKEN}" if with_cta else body

    shorts_title = (ai_data.get("shorts_title") or selected_title).strip()
    if "#shorts" not in shorts_title.lower():
        shorts_title = f"{shorts_title[:88]} #Shorts"
    return shorts_title[:98], shorts_script


# ==========================================
# 5. Smart Script Splitter (Strict 1000 Chars Limit)
# ==========================================
def split_script_into_chunks(script, max_chars=MAX_CHUNK_CHARACTERS):
    paragraphs = [p.strip() for p in script.split('\n\n') if p.strip()]
    chunks = []
    current_chunk = ""
    for p in paragraphs:
        if len(current_chunk) + len(p) + 2 <= max_chars:
            current_chunk += (p + "\n\n")
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = ""
           
            if len(p) > max_chars:
                sentences = re.split(r'([।!?\n])', p)
                sub_chunk = ""
                for i in range(0, len(sentences), 2):
                    sentence = sentences[i]
                    punct = sentences[i+1] if i+1 < len(sentences) else ""
                    full_sentence = sentence + punct
                   
                    if len(sub_chunk) + len(full_sentence) <= max_chars:
                        sub_chunk += full_sentence
                    else:
                        if sub_chunk:
                            chunks.append(sub_chunk.strip())
                        sub_chunk = full_sentence
                if sub_chunk:
                    chunks.append(sub_chunk.strip())
            else:
                current_chunk = p + "\n\n"
    if current_chunk:
        chunks.append(current_chunk.strip())
    return chunks


# ==========================================
# 6. Voice: Kokoro (main) + Edge TTS (backup)
# ==========================================
EDGE_TTS_MAX_RETRIES = 4
EDGE_TTS_RETRY_DELAYS = [8, 20, 40]
EDGE_TTS_CHUNK_GAP_SECONDS = 3


def generate_edge_tts_voice(text, output_audio_path, speed=1.0):
    """Edge TTS ko transient NoAudioReceived/network errors par retry karta hai."""
    voice = "hi-IN-MadhurNeural"

    async def _save():
        communicate = edge_tts.Communicate(text, voice, rate=f"{round((speed - 1) * 100):+d}%")
        await communicate.save(output_audio_path)

    last_error = None
    for attempt in range(1, EDGE_TTS_MAX_RETRIES + 1):
        try:
            if os.path.exists(output_audio_path):
                os.remove(output_audio_path)
            # Har attempt ka fresh event loop/socket session rakho.
            asyncio.run(_save())
            if not os.path.exists(output_audio_path):
                raise RuntimeError("Edge TTS ne output file create nahi ki.")
            size = os.path.getsize(output_audio_path)
            if size < 1024:
                raise RuntimeError(f"Edge TTS output bahut chhota/incomplete hai ({size} bytes).")
            print(f"✅ Edge TTS {voice}: Part audio ready ({size} bytes), attempt {attempt}.")
            return True
        except Exception as e:
            last_error = e
            if os.path.exists(output_audio_path):
                try:
                    os.remove(output_audio_path)
                except OSError:
                    pass
            if attempt < EDGE_TTS_MAX_RETRIES:
                wait = EDGE_TTS_RETRY_DELAYS[min(attempt - 1, len(EDGE_TTS_RETRY_DELAYS) - 1)]
                print(f"⚠️ Edge TTS {voice} attempt {attempt}/{EDGE_TTS_MAX_RETRIES} failed: {e}. {wait}s baad retry.")
                time.sleep(wait)
            else:
                print(f"❌ Edge TTS {voice} all {EDGE_TTS_MAX_RETRIES} attempts failed: {e}")
    raise RuntimeError(f"Edge TTS {voice} failed after retries: {last_error}")


def _synthesize_edge_chunks(chunks, temp_dir, speed):
    """Backup awaaz: saare chunks Edge TTS se. Part files ki list, fail hone par None."""
    parts = []
    for idx, chunk in enumerate(chunks, start=1):
        part_filename = os.path.join(temp_dir, f"part_{idx:03d}.mp3")
        try:
            if idx > 1 and EDGE_TTS_CHUNK_GAP_SECONDS:
                time.sleep(EDGE_TTS_CHUNK_GAP_SECONDS)
            print(f"🔊 Generating Part {idx}/{len(chunks)} via Edge TTS ({EDGE_TTS_MAX_RETRIES} retry-safe attempts)...")
            generate_edge_tts_voice(chunk, part_filename, speed)
        except Exception as e:
            print(f"❌ Part {idx} generation completely failed: {e}")
            return None
        parts.append(part_filename)
    return parts


def generate_male_voice_with_ffmpeg(text, output_audio_path, speed=LONG_VOICE_SPEED):
    print(f"🎙️ Generating Hindi Voiceover ({speed}x)...")
    temp_dir = "temp_voice"
    os.makedirs(temp_dir, exist_ok=True)

    audio_filter = 'loudnorm=I=-16:LRA=11:TP=-1.5'
    try:
        kokoro_wav = os.path.join(temp_dir, "kokoro.wav")
        kokoro_voice.synthesize(text, kokoro_wav, speed)
        audio_parts = [kokoro_wav]
        audio_filter = 'highpass=f=60,acompressor=threshold=-18dB:ratio=2.5:attack=10:release=150,' + audio_filter
        print(f"✅ Kokoro {kokoro_voice.VOICE}: awaaz ready.")
    except Exception as e:
        print(f"⚠️ Kokoro fail: {e}")
        send_telegram(f"⚠️ Kokoro awaaz nahi bana paaya, backup awaaz (hi-IN-MadhurNeural) se ban rahi hai.\n{str(e)[:300]}")
        chunks = split_script_into_chunks(text, max_chars=MAX_CHUNK_CHARACTERS)
        print(f"🧩 Script split into {len(chunks)} part(s) [Limit: {MAX_CHUNK_CHARACTERS} chars/part].")
        audio_parts = _synthesize_edge_chunks(chunks, temp_dir, speed)
    if not audio_parts:
        return False

    if audio_parts:
        print("🔗 Concatenating and Merging All Audio Parts sequentially...")
        list_file = os.path.join(temp_dir, "concat_list.txt")
       
        with open(list_file, "w", encoding="utf-8") as f:
            for p in audio_parts:
                clean_p = os.path.abspath(p).replace('\\', '/')
                f.write(f"file '{clean_p}'\n")
        
        try:
            # Re-encode to MP3 with fixed CBR to prevent broken headers/durations
            cmd_concat = [
                'ffmpeg', '-f', 'concat', '-safe', '0', '-i', list_file,
                '-af', audio_filter,
                '-ar', '44100',
                '-ac', '2',
                '-b:a', '128k',
                '-c:a', 'libmp3lame',
                '-write_xing', '0',
                '-y', output_audio_path
            ]
            subprocess.run(cmd_concat, capture_output=True, check=True)
            print(f"🔊 Final Audio merged successfully: {output_audio_path}")
            return True
        except Exception as e:
            print(f"❌ Audio Joining Error: {e}")
            return False
        finally:
            for f in audio_parts + [list_file]:
                if os.path.exists(f):
                    try:
                        os.remove(f)
                    except:
                        pass
    return False


# ==========================================
# 7. Video Compression & Assembly
# ==========================================
def ensure_1080p_ffmpeg(input_path, output_path, width=1920, height=1080):
    try:
        cmd = [
            'ffmpeg', '-i', input_path,
            '-vf', f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2',
            '-c:v', 'libx264', '-c:a', 'aac', '-b:a', '128k', '-preset', 'fast', '-y', output_path
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        return output_path
    except Exception:
        return input_path


def compress_video_with_ffmpeg(input_path, output_path, target_size_mb=95, width=1920, height=1080):
    current_size = os.path.getsize(input_path) / (1024 * 1024)
    if current_size <= target_size_mb:
        print(f"✅ Video size optimal: {current_size:.1f}MB")
        return ensure_1080p_ffmpeg(input_path, output_path, width, height)

    print(f"📦 Compressing Video from {current_size:.1f}MB...")
    temp_output = output_path.replace('.mp4', '_temp_compress.mp4')

    cmd = [
        'ffmpeg', '-i', input_path,
        '-vf', f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2',
        '-c:v', 'libx264', '-b:v', '1200k', '-maxrate', '2000k', '-bufsize', '4000k',
        '-c:a', 'aac', '-b:a', '96k', '-r', '24', '-preset', 'fast', '-y', temp_output
    ]
    try:
        subprocess.run(cmd, capture_output=True, check=True)
        if os.path.exists(output_path):
            os.remove(output_path)
        os.rename(temp_output, output_path)
        return output_path
    except Exception as e:
        print(f"⚠️ Compression failed, fallback to 1080p ensure: {e}")
        return ensure_1080p_ffmpeg(input_path, output_path, width, height)


def record_website_video(url, output_clip_path, target_duration, shorts=False, show_cta=True):
    """Website ki screen record karta hai.
    shorts=False -> 1920x1080 (lambi video), shorts=True -> 1080x1920 vertical (Shorts).
    Aakhri kuch second me neeche WhatsApp CTA patti dikhti hai."""
    mode = "Shorts 9:16" if shorts else "Long 16:9"
    print(f"📹 Auto-Recording Website for {target_duration:.1f}s ({mode})...")
    temp_dir = "temp_rec"
    os.makedirs(temp_dir, exist_ok=True)
    keywords = ["Result", "Admit Card", "Vacancy", "Apply", "Notification", "Download", "Eligibility"]

    if shorts:
        # 540x960 par record hota hai (mobile jaisa layout); Playwright video ko scale nahi karta,
        # isliye 1080x1920 me bada karna create_video_with_ffmpeg me hota hai
        view_w, view_h, out_w, out_h, dsf = 540, 960, 540, 960, 1
        zoom, scroll_step = 1.2, 3.0
        cta_seconds, cta_scale, cta_bottom = SHORTS_CTA_SECONDS, 1.0, "18%"  # neeche Shorts ke buttons/title se bachne ke liye thoda upar
    else:
        view_w, view_h, out_w, out_h, dsf = 1920, 1080, 1920, 1080, 1
        zoom, scroll_step = 1.4, 1.5
        cta_seconds, cta_scale, cta_bottom = LONG_CTA_SECONDS, 1.6, "0"

    cta_js = """
    ([text, number, scale, bottom]) => {
        if (document.getElementById('bk-cta-bar')) return;
        const d = document.createElement('div');
        d.id = 'bk-cta-bar';
        d.style.cssText = 'position:fixed;left:0;right:0;bottom:' + bottom + ';z-index:2147483647;text-align:center;' +
            'background:linear-gradient(90deg,#15803d,#16a34a);color:#fff;box-shadow:0 -6px 20px rgba(0,0,0,.45);' +
            'font-family:"Noto Sans Devanagari","Noto Sans",Arial,sans-serif;padding:' + (14 * scale) + 'px 8px;';
        d.innerHTML = '<div style="font-size:' + (24 * scale) + 'px;font-weight:700;">📲 ' + text + '</div>' +
            '<div style="font-size:' + (42 * scale) + 'px;font-weight:900;letter-spacing:2px;margin-top:4px;">' + number + '</div>';
        document.documentElement.appendChild(d);
    }
    """

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={'width': view_w, 'height': view_h}, device_scale_factor=dsf,
                record_video_dir=temp_dir,
                record_video_size={'width': out_w, 'height': out_h}
            )

            page = context.new_page()
            rec_start = time.time()  # recording isi pal se shuru hoti hai
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            time.sleep(3)
            page.evaluate(f"document.body.style.zoom = '{zoom}'")
            time.sleep(1)

            js_code = """
            (keywords) => {
                keywords.forEach(kw => {
                    const regex = new RegExp(`(${kw})`, 'gi');
                    const elements = document.querySelectorAll('p, li, span, td, h1, h2, h3, div, a, strong');
                    elements.forEach(el => {
                        if (el.children.length === 0 && el.innerText && regex.test(el.innerText)) {
                            el.innerHTML = el.innerText.replace(
                                regex,
                                '<mark style="background-color: #fef08a; color: #000; padding: 2px 4px; font-weight: bold;">$1</mark>'
                            );
                        }
                    });
                });
            }
            """
            page.evaluate(js_code, keywords)
            time.sleep(1)

            start_time = time.time()
            max_duration = target_duration

            # Final video clip ke pehle `target_duration` second hi lete hain (rec_start se),
            # isliye CTA usi ghadi ke hisab se aakhri cta_seconds me dikhana hai.
            cta_at = max(0.0, target_duration - cta_seconds - 0.5)
            cta_shown = False

            page_height = page.evaluate("document.body.scrollHeight")
            viewport_height = page.evaluate("window.innerHeight")
            total_scroll = max(0, page_height - viewport_height)

            current_scroll = 0
            direction = 1

            while time.time() - start_time < max_duration:
                if show_cta and not cta_shown and time.time() - rec_start >= cta_at:
                    page.evaluate(cta_js, [CTA_BAR_TEXT, CTA_NUMBER, cta_scale, cta_bottom])
                    cta_shown = True

                current_scroll += scroll_step * direction
                if current_scroll > total_scroll:
                    current_scroll = total_scroll
                    direction = -1
                elif current_scroll < 0:
                    current_scroll = 0
                    direction = 1

                page.evaluate(f"window.scrollTo(0, {current_scroll})")
                time.sleep(0.04)
            rec_path = page.video.path()
            context.close()
            browser.close()

            if os.path.exists(rec_path):
                if os.path.exists(output_clip_path):
                    os.remove(output_clip_path)
                os.rename(rec_path, output_clip_path)
                print(f"✅ Website Recording Saved!")
                return True

    except Exception as e:
        print(f"⚠️ Screen Recording Warning: {e}")
        return False


def get_audio_duration_robust(audio_path):
    """
    4-Layer Fallback method to get the true duration of the audio file in seconds.
    """
    # 1. FFprobe Stream Duration
    try:
        cmd = [
            'ffprobe', '-v', 'error', '-select_streams', 'a:0',
            '-show_entries', 'stream=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        dur = float(res.stdout.strip())
        if dur > 2.0:
            return dur
    except Exception:
        pass
    
    # 2. FFprobe Format Duration
    try:
        cmd = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        dur = float(res.stdout.strip())
        if dur > 2.0:
            return dur
    except Exception:
        pass
    
    # 3. MoviePy AudioFileClip
    try:
        a = AudioFileClip(audio_path)
        dur = float(a.duration)
        a.close()
        if dur > 2.0:
            return dur
    except Exception:
        pass
    
    # 4. File Size Estimation Fallback (128kbps MP3 calculation)
    try:
        file_size_bytes = os.path.getsize(audio_path)
        # 128 kbps = 16000 bytes per second
        estimated_dur = file_size_bytes / 16000.0
        if estimated_dur > 2.0:
            return estimated_dur
    except Exception:
        pass
    
    return 60.0  # Safe Default


def _load_font(size):
    for name in ("DejaVuSans-Bold.ttf", "NotoSansDevanagari-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def create_video_with_ffmpeg(audio_path, post_url, video_title, output_video_path, shorts=False, show_cta=True):
    """shorts=False -> 1920x1080 lambi video, shorts=True -> 1080x1920 vertical Shorts."""
    width, height = (1080, 1920) if shorts else (1920, 1080)
    max_seconds = SHORTS_MAX_SECONDS if shorts else LONG_VIDEO_MAX_SECONDS
    print(f"🎬 Assembling {'Shorts 1080x1920' if shorts else '1080p HD'} Video...")
    temp_img_path = "temp_frame_1080p.png"
    web_clip_path = "temp_website_clip.mp4"
    temp_video_path = output_video_path.replace('.mp4', '_temp.mp4')

    try:
        # ⚡ 4-Layer Robust Duration Fetch
        exact_duration = get_audio_duration_robust(audio_path)
        duration = min(exact_duration, max_seconds)
        print(f"⏱️ Calculated Exact Audio Duration: {duration:.2f} seconds")
        if exact_duration > max_seconds:
            print(f"⚠️ Awaaz {exact_duration:.1f}s hai, video {max_seconds}s par kat jayega.")

        audio = AudioFileClip(audio_path)
        record_success = record_website_video(post_url, web_clip_path, duration, shorts=shorts, show_cta=show_cta)

        if record_success and os.path.exists(web_clip_path):
            bg_video = VideoFileClip(web_clip_path)
            if bg_video.size != (width, height):
                bg_video = bg_video.resize(newsize=(width, height))

            bg_video = bg_video.loop(duration=duration) if bg_video.duration < duration else bg_video.subclip(0, duration)
            final_video = bg_video.set_audio(audio)
        else:
            img = Image.new('RGB', (width, height), color=(15, 23, 42))
            draw = ImageDraw.Draw(img)
            draw.rectangle([(60, 50), (width - 60, height - 50)], outline=(234, 179, 8), width=5)

            x = 90 if shorts else 140
            y0 = 400 if shorts else 150
            title_font = _load_font(40)
            cta_font = _load_font(48 if shorts else 56)
            number_font = _load_font(80 if shorts else 96)

            draw.text((x, y0), "BK GROWUP - GOVT JOB UPDATE", fill=(234, 179, 8), font=title_font)
            wrapped_title = textwrap.fill(video_title[:90], width=26 if shorts else 55)
            draw.multiline_text((x, y0 + 100), wrapped_title, fill=(255, 255, 255), font=title_font, spacing=12)
            if show_cta:
                draw.text((x, y0 + 500), "FORM BHARWANE KE LIYE\nWHATSAPP KARE:", fill=(134, 239, 172), font=cta_font)
                draw.text((x, y0 + 650), CTA_NUMBER, fill=(255, 255, 255), font=number_font)

            img.save(temp_img_path)
            final_video = ImageClip(temp_img_path).set_duration(duration).set_audio(audio)

        final_video.write_videofile(temp_video_path, fps=24, codec='libx264', audio_codec='aac', verbose=False, logger=None)

        final_video.close()
        audio.close()
        if 'bg_video' in locals():
            bg_video.close()

        compressed_path = compress_video_with_ffmpeg(temp_video_path, output_video_path, width=width, height=height)
        return True

    except Exception as e:
        print(f"❌ Video Assembly Error: {e}")
        return False
    finally:
        for f in [temp_img_path, web_clip_path, temp_video_path]:
            if os.path.exists(f) and f != output_video_path:
                try:
                    os.remove(f)
                except:
                    pass


# ==========================================
# 7b. Thumbnail Maker — BGCAREER fixed background templates
# Templates are stored in thumbnail_templates/{vacancy,admit_card,result}.jpg
# If a template is missing, the legacy video-frame thumbnail is used as a safe fallback.
# ==========================================
THUMB_W, THUMB_H = 1280, 720
THUMB_MAX_BYTES = 2 * 1024 * 1024
THUMB_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "thumbnail_templates")


def _load_font_for_word(word, size):
    """Hindi ke liye Noto Sans Devanagari; English ke liye Poppins."""
    import glob
    if re.search(r'[\u0900-\u097F]', word or ''):
        candidates = sorted(glob.glob("/usr/share/fonts/**/NotoSansDevanagari-Bold.ttf", recursive=True))
        candidates += sorted(glob.glob("/usr/share/fonts/**/NotoSansDevanagari*.ttf", recursive=True))
    else:
        candidates = [
            os.path.expanduser("~/.local/share/fonts/Poppins.ttf"),
            "/usr/share/fonts/truetype/poppins/Poppins-ExtraBold.ttf",
            "/usr/share/fonts/truetype/poppins/Poppins-Bold.ttf",
        ]
    candidates += ["DejaVuSans-Bold.ttf"]
    for name in candidates:
        try:
            font = ImageFont.truetype(name, size)
            if os.path.basename(name) == "Poppins.ttf":
                try:
                    font.set_variation_by_axes([800])
                except Exception:
                    pass
            return font
        except Exception:
            continue
    return _load_font(size)


def _fit_template(image, width, height):
    scale = max(width / image.width, height / image.height)
    nw, nh = int(image.width * scale), int(image.height * scale)
    image = image.resize((nw, nh), Image.Resampling.LANCZOS)
    left, top = max(0, (nw - width) // 2), max(0, (nh - height) // 2)
    return image.crop((left, top, left + width, top + height))


def _wrap_mixed_text(draw, text, size, max_width, stroke):
    words = text.split()
    lines, current = [], []
    for word in words:
        trial = current + [word]
        width = sum(draw.textlength(w, font=_load_font_for_word(w, size)) for w in trial)
        width += draw.textlength(" ", font=_load_font_for_word(" ", size)) * max(0, len(trial) - 1)
        if width + stroke * 2 <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = [word]
    if current:
        lines.append(current)
    return lines


def _clean_thumbnail_text(text):
    text = re.sub(r'[\U00010000-\U0010FFFF☀-➿️‍]', '', text or '')
    return re.sub(r'\s+', ' ', text).strip()


def _split_thumbnail_title(title, max_parts=2):
    """Title ko natural word boundary par boxes ke liye baantta hai."""
    words = _clean_thumbnail_text(title).split()
    if not words:
        return ["सरकारी नौकरी अपडेट"]
    if max_parts == 1 or len(words) < 3:
        return [" ".join(words)]
    split_at = (len(words) + 1) // 2
    return [" ".join(words[:split_at]), " ".join(words[split_at:])]


def _draw_text_in_box(draw, text, box, width, height, fill, stroke_fill=(0, 0, 0)):
    """Normalized template box ke andar text ko auto-fit karke center karta hai."""
    x1, y1, x2, y2 = box
    left, top = int(x1 * width), int(y1 * height)
    right, bottom = int(x2 * width), int(y2 * height)
    pad_x, pad_y = max(12, int(width * 0.012)), max(6, int(height * 0.012))
    max_w, max_h = right - left - 2 * pad_x, bottom - top - 2 * pad_y
    stroke = max(1, int(width * 0.0025))
    chosen = None
    for size in range(int((bottom-top) * 0.58), 17, -2):
        lines = _wrap_mixed_text(draw, text, size, max_w, stroke)
        line_h = int(size * 1.15)
        if len(lines) <= 2 and line_h * len(lines) <= max_h:
            chosen = (size, lines, line_h)
            break
    if chosen is None:
        size = max(18, int((bottom-top) * 0.30))
        lines = _wrap_mixed_text(draw, text, size, max_w, stroke)[:2]
        chosen = (size, lines, int(size * 1.15))
    size, lines, line_h = chosen
    y = top + (bottom - top - line_h * len(lines)) // 2
    for line in lines:
        fonts = [_load_font_for_word(word, size) for word in line]
        word_widths = [draw.textlength(word, font=font) for word, font in zip(line, fonts)]
        gap = size * 0.18
        total_w = sum(word_widths) + gap * max(0, len(line) - 1)
        x = left + (right - left - total_w) / 2
        for word, font, word_w in zip(line, fonts, word_widths):
            draw.text((int(x), int(y)), word, font=font, fill=fill,
                      stroke_width=stroke, stroke_fill=stroke_fill)
            x += word_w + gap
        y += line_h


def create_thumbnail(video_path, title, output_path, content_type=None, shorts=False):
    """Long thumbnail 1280x720; Reel/Shorts cover 1080x1920."""
    frame_path = output_path.rsplit('.', 1)[0] + '_frame.png'
    width, height = (1080, 1920) if shorts else (1280, 720)
    try:
        kind = (content_type or detect_content_type(title or "", "")).strip().lower()
        if kind not in ("vacancy", "admit", "result"):
            kind = "vacancy"
        template_name = {"vacancy": "vacancy.jpg", "admit": "admit_card.jpg", "result": "result.jpg"}[kind]
        template_path = os.path.join(THUMB_TEMPLATE_DIR, template_name)
        if os.path.exists(template_path):
            bg = _fit_template(Image.open(template_path).convert("RGB"), width, height)
            print(f"🖼️ {'Vertical 9:16' if shorts else 'Horizontal 16:9'} template: {template_name}")
        else:
            print(f"⚠️ Template missing: {template_path}; using video frame fallback.")
            bg = None
            try:
                subprocess.run(['ffmpeg', '-y', '-ss', '3', '-i', video_path, '-frames:v', '1', frame_path],
                               capture_output=True, check=True)
                if os.path.exists(frame_path):
                    bg = _fit_template(Image.open(frame_path).convert('RGB'), width, height)
                    bg = bg.filter(ImageFilter.GaussianBlur(6))
                    bg = Image.blend(bg, Image.new('RGB', (width, height), (15, 23, 42)), 0.55)
            except Exception as e:
                print(f"⚠️ Frame fallback failed: {e}")
            if bg is None:
                bg = Image.new('RGB', (width, height), (15, 23, 42))

        draw = ImageDraw.Draw(bg)
        clean_title = _clean_thumbnail_text(title)[:120] or "सरकारी नौकरी अपडेट"

        if not shorts:
            # Red outlines shown in the user's guide images are NOT part of the templates.
            # Text is placed only inside those indicated blank areas.
            if kind == "result":
                parts = _split_thumbnail_title(clean_title, 2)
                _draw_text_in_box(draw, parts[0],
                                  (0.063, 0.085, 0.586, 0.337),
                                  width, height, fill=(255, 255, 255))
                if len(parts) > 1:
                    _draw_text_in_box(draw, parts[1],
                                      (0.124, 0.350, 0.545, 0.515),
                                      width, height, fill=(35, 27, 18))
            elif kind == "admit":
                parts = _split_thumbnail_title(clean_title, 2)
                _draw_text_in_box(draw, parts[0],
                                  (0.071, 0.037, 0.557, 0.228),
                                  width, height, fill=(20, 20, 20))
                if len(parts) > 1:
                    _draw_text_in_box(draw, parts[1],
                                      (0.082, 0.219, 0.603, 0.350),
                                      width, height, fill=(25, 25, 25))
            else:
                _draw_text_in_box(draw, clean_title,
                                  (0.040, 0.024, 0.685, 0.222),
                                  width, height, fill=(255, 255, 255))
        else:
            # 9:16 cover: keep its existing vertical headline treatment unchanged.
            stroke, max_width = 3, width - 90
            chosen = None
            for size in range(92, 29, -3):
                lines = _wrap_mixed_text(draw, clean_title, size, max_width, stroke)
                line_h = int(size * 1.18)
                if len(lines) <= 3 and line_h * len(lines) <= int(height * 0.22) - 12:
                    chosen = (size, lines, line_h)
                    break
            if chosen is None:
                size = 30
                chosen = (size, _wrap_mixed_text(draw, clean_title, size, max_width, stroke)[:3],
                          int(size * 1.18))
            size, lines, line_h = chosen
            y = max(12, (int(height * 0.22) - line_h * len(lines)) // 2)
            for line in lines:
                fonts = [_load_font_for_word(word, size) for word in line]
                widths = [draw.textlength(word, font=font) for word, font in zip(line, fonts)]
                gap = size * 0.18
                x = max(24, (width - sum(widths) - gap * max(0, len(line) - 1)) / 2)
                for word, font, word_width in zip(line, fonts, widths):
                    draw.text((int(x), y), word, font=font, fill=(255, 193, 7),
                              stroke_width=stroke, stroke_fill=(0, 0, 0))
                    x += word_width + gap
                y += line_h

        quality = 92
        bg.save(output_path, 'JPEG', quality=quality, optimize=True)
        while os.path.getsize(output_path) > 2 * 1024 * 1024 and quality > 50:
            quality -= 10
            bg.save(output_path, 'JPEG', quality=quality, optimize=True)
        print(f"🖼️ Thumbnail ready: {output_path} ({width}x{height})")
        return True
    except Exception as e:
        print(f"⚠️ Thumbnail error: {e}")
        return False
    finally:
        if os.path.exists(frame_path):
            try:
                os.remove(frame_path)
            except Exception:
                pass

def prepend_cover_frame(video_path, cover_path, seconds=1.5):
    """Designed 9:16 cover ko reel ka first frame banata hai (Buffer API custom image accept nahi karta)."""
    if not cover_path or not os.path.exists(cover_path):
        return False
    temp_path = video_path.rsplit(".", 1)[0] + "_cover_intro.mp4"
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-t", str(seconds), "-i", cover_path,
        "-i", video_path,
        "-filter_complex",
        "[0:v]scale=1080:1920,fps=30,setsar=1,format=yuv420p[cover];"
        "[1:v]scale=1080:1920,fps=30,setsar=1,format=yuv420p[main];"
        "[cover][main]concat=n=2:v=1:a=0[v];"
        "[1:a]adelay=1500:all=1,asetpts=PTS-STARTPTS[a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "23", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", temp_path
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        os.replace(temp_path, video_path)
        print(f"🖼️ Designed cover first frame me add ho gaya ({seconds}s).")
        return True
    except Exception as e:
        print(f"⚠️ Cover frame video me add nahi hua: {e}")
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return False


# 8. YouTube Auto Uploader
# ==========================================
def set_youtube_thumbnail(youtube, video_id, thumbnail_path):
    """Upload custom thumbnail with retry; avoid videos.list processingDetails read scope."""
    try:
        import time as _time
        for attempt in range(18):
            try:
                media = MediaFileUpload(thumbnail_path, mimetype='image/jpeg', resumable=False)
                youtube.thumbnails().set(videoId=video_id, media_body=media).execute()
                print("🖼️ Custom thumbnail YouTube par set ho gaya.")
                return True
            except Exception as upload_error:
                error_text = str(upload_error)
                if "insufficient authentication scopes" in error_text.lower() or "insufficientpermissions" in error_text.lower():
                    raise
                if attempt == 17:
                    raise
                print(f"⏳ Thumbnail abhi accept nahi hua; retry {attempt + 1}/18: {error_text}")
                _time.sleep(10)
    except Exception as e:
        print(f"⚠️ Thumbnail set nahi hua: {e}")
        send_telegram(f"⚠️ Video upload ho gaya lekin thumbnail set nahi hua:\n{e}")
        return False


def upload_to_youtube(video_path, title, description, tags, thumbnail_path=None, queue='long', stock=False):
    # Default UNLISTED. Badalna ho to GitHub me YOUTUBE_PRIVACY env var (public / unlisted / private) do.
    privacy = os.environ.get("YOUTUBE_PRIVACY", "unlisted").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "unlisted"
    print(f"📤 Uploading Video to YouTube as {privacy.upper()}...")
    youtube = get_youtube_service(queue)
    if not youtube:
        print("⚠️ YouTube Upload Skipped.")
        return None
    tags_list = tags if isinstance(tags, list) else [t.strip() for t in str(tags).split(',')]
    body = {
        'snippet': {
            'title': " ".join(re.sub(r"\s*(?<!\d):\s*|\s*:(?!\d)\s*", " : ", title).split())[:98],
            'description': description[:4900],
            'tags': [t[:30] for t in tags_list[:20]],
            'categoryId': '27'
        },
        'status': {
            'privacyStatus': privacy,
            'selfDeclaredMadeForKids': False
        }
    }
    # YT_SCHEDULE_TIMES set ho to video private upload hogi aur agle khali time par apne aap public.
    # Stock video: private rahegi, time stock_manager baad me deta hai.
    slot = None if stock else yt_schedule.next_slot(queue)
    if stock:
        body['status']['privacyStatus'] = 'private'
    if slot:
        body['status']['privacyStatus'] = 'private'
        body['status']['publishAt'] = yt_schedule.rfc3339(slot)
        print(f"⏰ Schedule: {yt_schedule.label(slot)}")
    try:
        # YouTube kabhi kabhi 500/503 deta hai - 3 baar dobara koshish (har baar naya upload).
        import time as _t
        response = None
        for attempt in range(1, 4):
            try:
                media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
                request = youtube.videos().insert(part=','.join(body.keys()), body=body, media_body=media)
                response = None
                while response is None:
                    status, response = request.next_chunk()
                    if status:
                        print(f"⏳ Upload Progress: {int(status.progress() * 100)}%")
                break
            except Exception as err:
                code = getattr(getattr(err, 'resp', None), 'status', 0)
                if attempt < 3 and (code in (500, 502, 503, 504) or code == 0):
                    print(f"⚠️ Upload try {attempt} fail ({err}); 60s baad dobara...")
                    _t.sleep(60)
                    continue
                raise
        video_id = response.get('id')
        print(f"✅ Video Uploaded Successfully! URL: https://youtu.be/{video_id}")
        if slot:
            yt_schedule.mark_used(queue, slot)
            send_telegram(f"⏰ Video {yt_schedule.label(slot)} par public hogi (tab tak private):\n{title}")
        # Shorts par custom thumbnail nahi lagate (feed me dikhta nahi, 2nd channel par 403 aata tha)
        if queue != 'shorts' and thumbnail_path and os.path.exists(thumbnail_path):
            set_youtube_thumbnail(youtube, video_id, thumbnail_path)
        return f"https://youtu.be/{video_id}"
    except Exception as e:
        print(f"❌ YouTube Upload Failed: {e}")
        return None


def get_post_url():
    """URL 3 jagah se aa sakta hai: env var (GitHub Actions/Telegram), CLI argument, ya manual input (local test)."""
    import sys
    if os.environ.get("POST_URL", "").strip():
        return os.environ["POST_URL"].strip()
    if len(sys.argv) > 1 and sys.argv[1].strip():
        return sys.argv[1].strip()
    return input("\n🔗 Enter Blogger Post URL: ").strip()


# ==========================================
# 8b. Backup Stock Video (evergreen) — YouTube par private upload
# ==========================================
def stock_prompt(topic):
    return f"""
    You write evergreen Hindi YouTube videos for the channel 'BK GrowUp' (government exam students).
    TOPIC: {topic}

    This video may be published up to two weeks later, so:
    - NO dates, years, last dates, results, admit cards, vacancy counts, cut-offs, salaries, fees, prices or offers.
    - NO words like आज, अभी, ताज़ा खबर, breaking.
    - Only well established, stable facts and practical advice. If unsure about a fact, leave it out.
    - No phone number or WhatsApp line.

    Write simple conversational Hindi, 500 to 650 words, in short paragraphs.

    Output strictly raw JSON:
    {{"seo_title": ["Hindi title"], "video_script": "...", "seo_description": "...",
      "tags": ["..."], "hashtags": "#..."}}
    """


def create_stock_page(title, script, path):
    """Screen recording ke liye topic ka apna simple page."""
    from html import escape
    from pathlib import Path
    cards = "".join(f"<p>{escape(p)}</p>" for p in script.split("\n\n") if p.strip())
    Path(path).write_text(
        "<!doctype html><meta charset='utf-8'><style>"
        "body{margin:0;background:#0f172a;color:#f8fafc;font-family:'Noto Sans Devanagari',sans-serif}"
        "main{max-width:900px;margin:auto;padding:60px 24px}"
        "h1{color:#facc15;font-size:44px}p{background:#1e293b;border-radius:14px;padding:24px;"
        "font-size:28px;line-height:1.7}</style>"
        f"<main><h1>{escape(title)}</h1>{cards}</main>", encoding="utf-8")
    return Path(path).resolve().as_uri()


def create_stock_thumbnail(title, path):
    """Vacancy/Result template me tareekh likhi hoti hai, isliye stock ka saada thumbnail."""
    bg = Image.new("RGB", (THUMB_W, THUMB_H), (15, 23, 42))
    draw = ImageDraw.Draw(bg)
    draw.rectangle([(30, 30), (THUMB_W - 30, THUMB_H - 30)], outline=(250, 204, 21), width=10)
    first, *rest = _split_thumbnail_title(title, 2)
    _draw_text_in_box(draw, first, (0.06, 0.14, 0.94, 0.50), THUMB_W, THUMB_H, fill=(255, 255, 255))
    if rest:
        _draw_text_in_box(draw, rest[0], (0.06, 0.52, 0.94, 0.86), THUMB_W, THUMB_H, fill=(250, 204, 21))
    bg.save(path, "JPEG", quality=90)
    return path


def run_stock_pipeline(topic):
    stock_manager.mark_topic(topic)  # fail ho to bhi agli baar doosra topic aaye
    ai_data = generate_youtube_assets(topic, topic, prompt_override=stock_prompt(topic))
    if not ai_data:
        send_telegram(f"❌ Stock script nahi ban paayi:\n{topic}")
        return
    os.makedirs("bot_outputs", exist_ok=True)
    name = f"bot_outputs/stock_{int(time.time())}"
    titles = ai_data.get("seo_title")
    title = titles[0] if isinstance(titles, list) and titles else topic
    script = ai_data["video_script"]
    page = create_stock_page(title, script, f"{name}.html")
    if not generate_male_voice_with_ffmpeg(script, f"{name}.mp3") or \
            not create_video_with_ffmpeg(f"{name}.mp3", page, title, f"{name}.mp4", show_cta=False):
        send_telegram(f"❌ Stock video nahi ban paaya:\n{topic}")
        return
    thumb = create_stock_thumbnail(title, f"{name}.jpg")
    description = f"{ai_data.get('seo_description', '')}\n\n{ai_data.get('hashtags', '')}"
    url = upload_to_youtube(f"{name}.mp4", title, description, ai_data.get("tags", []),
                            thumbnail_path=thumb, stock=True)
    if not url:
        send_telegram(f"❌ Stock video YouTube par upload nahi hua:\n{title}")
        return
    stock_manager.add(url.rsplit("/", 1)[-1], title, topic)
    send_telegram(f"📦 Naya stock video (private):\n{title}\n{url}\n"
                  f"Stock: {len(stock_manager.items())}/{stock_manager.TARGET}")


# ==========================================
# 9. Main Workflow
# ==========================================
def run_shorts_pipeline(post_url, shorts_title, shorts_script, shorts_desc, shorts_tags, audio_file, video_file, show_cta=True, content_type="vacancy"):
    """Shorts: awaaz -> vertical video -> YouTube upload.
    Yaha kuch fail ho to sirf Shorts skip hoti hai, lambi video par asar nahi padta."""
    try:
        print("=" * 50)
        print("🎞️ Shorts banana shuru...")
        print("=" * 50)
        if not generate_male_voice_with_ffmpeg(shorts_script, audio_file, speed=SHORTS_VOICE_SPEED) \
                or not os.path.exists(audio_file):
            send_telegram(f"❌ Shorts ki voice generation fail ho gayi, Shorts skip:\n{post_url}")
            return
        if not create_video_with_ffmpeg(audio_file, post_url, shorts_title, video_file, shorts=True, show_cta=show_cta) or not os.path.exists(video_file):
            send_telegram(f"❌ Shorts video assembly fail ho gaya, upload skip:\n{post_url}")
            return
        # Hinglish subtitles (fail ho to reel bina subtitle ke hi aage jati hai)
        try:
            from subtitles import add_hinglish_subtitles
            if not add_hinglish_subtitles(audio_file, shorts_script, video_file, cap_seconds=SHORTS_MAX_SECONDS):
                send_telegram("⚠️ Hinglish subtitle nahi lag paye, reel bina subtitle ke ja rahi hai.")
        except Exception as e:
            send_telegram(f"⚠️ Subtitle step me error (reel bina subtitle ke jayegi): {e}")
        # BK GrowUp ka ek hi permanent 9:16 cover sabhi Reels par use hoga.
        # File path: thumbnail_templates/bk_growup_cover.png
        # Cover par koi title/text overlay nahi lagaya jayega.
        thumb_file = video_file.replace(".mp4", "_thumbnail.jpg")
        fixed_cover = os.path.join(THUMB_TEMPLATE_DIR, "bk_growup_cover.png")
        if os.path.exists(fixed_cover):
            try:
                cover = _fit_template(Image.open(fixed_cover).convert("RGB"), 1080, 1920)
                cover.save(thumb_file, "JPEG", quality=95, optimize=True)
                print("🖼️ BK GrowUp fixed 9:16 cover loaded (same cover for every Reel).")
            except Exception as cover_error:
                print(f"⚠️ Fixed BK GrowUp cover load failed; using generated fallback: {cover_error}")
                if not create_thumbnail(video_file, shorts_title, thumb_file, content_type=content_type, shorts=True):
                    thumb_file = None
        elif not create_thumbnail(video_file, shorts_title, thumb_file, content_type=content_type, shorts=True):
            thumb_file = None
        else:
            print("⚠️ Fixed BK GrowUp cover missing; generated fallback thumbnail used.")

        # Buffer custom cover image directly accept nahi karta: first 1.5 sec me cover frame rakho.
        if thumb_file:
            prepend_cover_frame(video_file, thumb_file, seconds=1.5)
        # Cover frame ke saath final reel ko Buffer queue me bhejo.
        try:
            from buffer_uploader import queue_reel
            queue_reel(video_file, f"{shorts_title}\n\n{shorts_desc}")
        except Exception as e:
            send_telegram(f"⚠️ Buffer queue me error (YouTube upload par asar nahi): {e}")
        yt_url = upload_to_youtube(video_file, shorts_title, shorts_desc, shorts_tags, thumbnail_path=thumb_file, queue='shorts')
        if yt_url:
            send_telegram(f"✅ Shorts upload ho gayi!\n{shorts_title}\n{yt_url}")
        else:
            send_telegram(f"❌ Shorts ban gayi lekin YouTube upload fail ho gaya:\n{shorts_title}")
    except Exception as e:
        send_telegram(f"❌ Shorts me error aaya (lambi video par asar nahi):\n{e}")


def main():
    print("=" * 50)
    print("🚀 BK GrowUp Auto Job Bot + Safe YouTube Uploader")
    print("=" * 50)

    stock_topic = os.environ.get("STOCK_TOPIC", "").strip()
    if stock_topic:
        run_stock_pipeline(stock_topic)
        return

    post_url = get_post_url()

    if post_url:
        send_telegram(f"🚀 Job shuru hua:\n{post_url}")
        blog_title, blog_content = extract_blogger_content(post_url)

        if not (blog_content and blog_title):
            send_telegram(f"❌ Page scrape nahi ho paya:\n{post_url}")

        if blog_content and blog_title:
            alert_date = os.environ.get("ALERT_DATE", "").strip()
            if alert_date:
                blog_content = ("NOTE: Yeh REMINDER video hai, nayi bharti nahi. Form ki last date "
                                f"{alert_date} paas hai; 'nayi vacancy' mat bolo.\n\n{blog_content}")
            ai_data = generate_youtube_assets(blog_title, blog_content)

            if not ai_data:
                send_telegram(f"❌ AI script/title generate nahi ho paya (Gemini + g4f dono fail):\n{post_url}")

            if ai_data:
                output_dir = "bot_outputs"
                os.makedirs(output_dir, exist_ok=True)

                clean_name_raw = re.sub(r'[^\w\s-]', '', blog_title)
                filtered_words = [
                    w for w in clean_name_raw.split()
                    if w.lower() not in ['bg_all_govt_job', 'bg', 'all', 'govt', 'job', 'bk', 'growup', 'http', 'https']
                ]

                if filtered_words:
                    filename_base = "_".join(filtered_words[:5])
                else:
                    filename_base = f"Job_Notification_{int(time.time())}"

                txt_file = os.path.join(output_dir, f"{filename_base}_package.txt")
                audio_file = os.path.join(output_dir, f"{filename_base}_audio.mp3")
                video_file = os.path.join(output_dir, f"{filename_base}_video.mp4")
                shorts_audio_file = os.path.join(output_dir, f"{filename_base}_shorts_audio.mp3")
                shorts_video_file = os.path.join(output_dir, f"{filename_base}_shorts_video.mp4")

                titles = ai_data.get("seo_title", [])
                selected_title = titles[0] if isinstance(titles, list) and titles else blog_title
                base_desc = f"{ai_data.get('seo_description', '')}\n\n{ai_data.get('hashtags', '')}"
                tags = ai_data.get('tags', [])
                if not isinstance(tags, list):
                    tags = [t.strip() for t in str(tags).split(',') if t.strip()]
                raw_script = ai_data.get('video_script', '')

                # WhatsApp CTA sirf Apply/Vacancy post par — Result / Admit Card post par nahi
                content_type = detect_content_type(blog_title, blog_content)
                show_cta = content_type in CTA_CONTENT_TYPES
                print(f"📊 Content type: {content_type.upper()} | WhatsApp CTA: {'HAAN' if show_cta else 'NAHI'}")
                cta_desc_prefix = f"{CTA_DESCRIPTION}\n\n" if show_cta else ""

                # Lambi video: (vacancy par) script ke end me CTA, description ki pehli line me CTA
                script = f"{raw_script.strip()}\n\n{CTA_SPOKEN}" if show_cta else raw_script.strip()
                seo_desc = f"{cta_desc_prefix}{base_desc}"

                # Shorts: alag chhoti script + CTA
                shorts_title, shorts_script = build_shorts_assets(ai_data, selected_title, raw_script, with_cta=show_cta)
                if alert_date:
                    shorts_title, shorts_script = last_date.apply(shorts_title, shorts_script, alert_date,
                                                                  CTA_SPOKEN, trim_to_words)
                shorts_desc = f"{cta_desc_prefix}{base_desc}\n\n#Shorts\n🔗 पूरी जानकारी: {post_url}"
                shorts_tags = list(tags) + ["shorts", "Shorts"]

                with open(txt_file, "w", encoding="utf-8") as f:
                    f.write(f"SELECTED TITLE: {selected_title}\n")
                    f.write(f"CONTENT TYPE: {content_type.upper()} | WHATSAPP CTA: {'YES' if show_cta else 'NO'}\n\n")
                    f.write("--- SCRIPT ---\n")
                    f.write(f"{script}\n\n")
                    f.write("--- SEO DESCRIPTION ---\n")
                    f.write(f"{seo_desc}\n\n")
                    f.write("--- TAGS ---\n")
                    f.write(f"{', '.join(tags)}\n\n")
                    f.write("--- SHORTS TITLE ---\n")
                    f.write(f"{shorts_title}\n\n")
                    f.write("--- SHORTS SCRIPT ---\n")
                    f.write(f"{shorts_script}\n")

                print(f"📄 Assets package saved at: {txt_file}")

                video_mode = os.environ.get("VIDEO_MODE", "both").strip().lower()
                if video_mode not in ("long", "shorts", "both"):
                    raise ValueError("VIDEO_MODE must be long, shorts, or both")
                print(f"🎬 Selected video mode: {video_mode.upper()}")

                # Long video pipeline — skip completely when running Shorts-only.
                if video_mode in ("long", "both"):
                    voice_success = generate_male_voice_with_ffmpeg(script, audio_file)
                    if voice_success and os.path.exists(audio_file):
                        video_success = create_video_with_ffmpeg(audio_file, post_url, selected_title, video_file, show_cta=show_cta)
                        if video_success and os.path.exists(video_file):
                            thumb_file = os.path.join(output_dir, f"{filename_base}_thumbnail.jpg")
                            if not create_thumbnail(video_file, selected_title, thumb_file, content_type=content_type):
                                thumb_file = None
                            yt_url = upload_to_youtube(video_file, selected_title, seo_desc, tags, thumbnail_path=thumb_file)
                            if yt_url:
                                send_telegram(f"✅ Video upload ho gaya!\n{selected_title}\n{yt_url}")
                            else:
                                send_telegram(f"❌ Video ban gaya lekin YouTube upload fail ho gaya:\n{selected_title}")
                        else:
                            send_telegram(f"❌ Video assembly fail ho gaya, upload skip:\n{post_url}")
                    else:
                        send_telegram(f"❌ Voice generation fail ho gaya, video/upload skip:\n{post_url}")

                # Shorts pipeline — skip completely when running Long-only.
                if video_mode in ("shorts", "both"):
                    run_shorts_pipeline(post_url, shorts_title, shorts_script, shorts_desc, shorts_tags,
                                        shorts_audio_file, shorts_video_file, show_cta=show_cta, content_type=content_type)

    else:
        send_telegram("❌ Koi URL nahi mila (POST_URL env var ya input khali tha).")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        err_text = f"❌ Bot crash ho gaya:\n{e}\n\n{traceback.format_exc()[-1500:]}"
        print(err_text)
        send_telegram(err_text)
        raise
