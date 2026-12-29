# Bk-growup- (BK GrowUp ऑटो वीडियो बॉट)

सरकारी जॉब / रिज़ल्ट / एडमिट कार्ड पोस्ट से हिंदी वीडियो और रील बनाकर YouTube, Instagram और Facebook पर डालता है। सब GitHub Actions पर चलता है।

## Workflows (`.github/workflows/`)

| Workflow | कब चलता है | क्या करता है |
|---|---|---|
| `run-job-bot.yml` (Run Job Bot) | `repository_dispatch: run_job_bot` या हाथ से | लंबा वीडियो (`VIDEO_MODE` डिफ़ॉल्ट `long`) |
| `run-job-reel-bot.yml` (Run Job Reel Bot) | रोज़ 3 बार (IST 02:47, 09:17, 14:17) और 04:23 पर अलर्ट, या हाथ से | Shorts/रील, पोस्ट खुद चुनता है; जिस भर्ती की आखिरी तारीख 2-3 दिन में हो उसकी reminder reel (एक भर्ती पर एक बार) |
| `stock.yml` (Backup Stock) | रोज़ 1 cron (23:55, नया stock) और हर Run Job Bot के बाद (खाली time भरना) | बैकअप (evergreen) वीडियो |
| `telegram-listener.yml` | हर 5 मिनट (GitHub cron अक्सर घंटों लेट होता है) | Telegram पर आया लिंक `run_job_bot` को भेजता है |
| `title-doctor.yml` (Title Doctor) | दिन में 4 बार / हाथ से | public वीडियो का title बदलता है: 1 घंटे पर 50 से कम, 24 घंटे पर 100 से कम, 48 घंटे पर 200 से कम views (72 घंटे तक 3 बार; 7-14 दिन पुराने, 200 से कम views वालों को सिर्फ़ रविवार को चौथी बार); आख़िरी बदलाव के 48 घंटे बाद रिपोर्ट |
| `repost-winner.yml` | रोज़ IST 11:07 / हाथ से | 2-6 दिन पुराने, 100+ views वाले सबसे अच्छे Short की reel Buffer पर एक बार और (`REPOST_MIN_VIEWS` से सीमा बदलें) |
| `static.yml` | `main` पर push | GitHub Pages deploy |

`run_job_bot` को Telegram listener के अलावा कोई बाहरी ट्रिगर भी भेज सकता है; उसका कोड इस रिपो में नहीं है।

## फ़ाइलें

| फ़ाइल | काम |
|---|---|
| `bg_auto_job_bot.py` | मुख्य बॉट: पेज पढ़ना, AI स्क्रिप्ट, आवाज़, वीडियो, थंबनेल, YouTube upload |
| `last_date.py` | आखिरी तारीख वाली reminder reel का चुनाव और title/script |
| `repost_winner.py` | अच्छा चली reel दोबारा डालता है; रिकॉर्ड `repost_state.json` |
| `auto_post.py` | रील के लिए नई पोस्ट चुनता है |
| `buffer_uploader.py` | रील को GitHub Release (`reels` tag) में डालकर Buffer से पोस्ट करता है |
| `yt_schedule.py` | YouTube के खाली time slot |
| `stock_manager.py`, `stock_topics.txt` | बैकअप वीडियो |
| `subtitles.py` | Shorts पर Hinglish subtitles (faster-whisper से timing) |
| `kokoro_voice.py` | मुख्य आवाज़ (Kokoro `hm_omega`), backup Edge TTS |
| `telegram_listener.py` | Telegram से लिंक लेना |
| `title_doctor.py` | कम views वाले वीडियो का title बदलना; रिकॉर्ड `title_state.json` (BG Automation dashboard में दिखता है); सिर्फ़ सुझाव चाहिए तो repo variable `TITLE_DOCTOR_MODE` = `dry` |
| `get_token.py` | YouTube token बनाना (PC पर) |

## State फ़ाइलें (बॉट खुद बदलता है, हाथ से न छेड़ें)

`reel_history.json` (रील बन चुकी पोस्ट), `uploaded.json` (Buffer पर गई रीलें), `yt_slots/` (भरे हुए time slot), `stock/`, `telegram_offset.txt`

## रील बॉट का नियम

- पोस्ट की सूची: `bgsarkariresult/bgsarkariresult` रिपो की `data/jobs.json`।
- सिर्फ़ पिछले 3 दिन की पोस्ट; आख़िरी तारीख निकल चुकी वैकेंसी नहीं।
- रील न बने तो अगली बार फिर कोशिश; 2 बार फ़ेल होने पर पोस्ट छोड़ दी जाती है।
- `post_url` खाली छोड़ें तो बॉट खुद चुनता है।

## YouTube और Buffer

- YouTube slots: 08:07, 15:00, 20:00 IST (`YT_SCHEDULE_TIMES`)। लंबे वीडियो और Shorts की कतार अलग है।
- Buffer का डिफ़ॉल्ट mode `addToQueue` है (`vars.BUFFER_MODE` से बदलता है)।

## बैकअप स्टॉक

- evergreen वीडियो YouTube पर PRIVATE upload रहते हैं (लक्ष्य 9)।
- किसी time पर नया लंबा वीडियो schedule न हो तो stock वीडियो public होता है।
- stock पूरा हो तो रोज़ 15:00 पर सबसे पुराना stock वीडियो जाता है।
- 15 दिन से पुराना stock publish नहीं होता।

## AI और Secrets

स्क्रिप्ट: Gemini (3 keys, मॉडल क्रम `GEMINI_MODELS`: `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-3.6-flash`) → Groq → g4f।

Secrets (Settings → Secrets → Actions), सिर्फ़ नाम:
`GEMINI_API_KEY_1/2/3`, `GROQ_API_KEY`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_TOKEN` (लंबे वीडियो, stock), `YT_CLIENT_1`, `YT_TOKEN_1` (Shorts वाला 2nd channel), `BUFFER_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GH_PAT`
(वैकल्पिक: `BUFFER_INSTAGRAM_CHANNEL_ID`, `BUFFER_OTHER_CHANNEL_IDS`)

## समस्या आए तो

- `invalid_grant`: YouTube token एक्सपायर। `python get_token.py` चलाकर `YOUTUBE_TOKEN` अपडेट करें (token में `youtube` permission ज़रूरी)।
- Gemini `503` / `429`: सर्वर व्यस्त या quota ख़त्म; बॉट Groq पर चला जाता है।
- रन हरा दिखे तब भी log या Telegram देखें; upload फ़ेल होने पर भी रन `success` हो सकता है।

## काम का इतिहास

- 2026-12-22: रील बॉट ऑटोमैटिक किया (`auto_post.py`, `reel_history.json`, schedule)। पहला ऑटोमैटिक रन अभी जाँचना बाकी है।
- 2026-12-22: Telegram Link Listener में push से पहले `git pull --rebase` और दोबारा कोशिश जोड़ी (टकराव से रन फेल होता था)।
- 2026-12-24: Title Doctor जोड़ा (auto mode)।
- 2026-12-24: Title Doctor में Gemini के बाद Groq backup जोड़ा।
- 2026-12-24: Title Doctor की अंक-जाँच सख़्त की (10k = 10000)।
- 2026-12-24: Gemini मॉडल का नया क्रम: `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-3.6-flash`। एक मॉडल सारी keys पर आज़माया जाता है, फिर अगला। workflow में `GEMINI_MODELS` से क्रम बदल सकते हैं। नकली API जवाब से जाँचा; असली रन पर जाँच बाकी।
- 2026-12-24: Title Doctor का नया नियम: 1 घंटा/50, 24 घंटे/100, 48 घंटे/200; 3 बार तक; नए और बदले title में colon के दोनों तरफ़ space; नया title पुराने की लिपि में ही। नकली डेटा से जाँचा।
- 2026-12-25: Backup Stock का हर आधे घंटे वाला cron हटाया; अब cron रोज़ 1 बार (23:55 IST)। खाली time हर Run Job Bot के बाद भरा जाता है।
- 2026-12-25: Title Doctor अब दिन में 4 बार चलता है (IST 05:53, 11:53, 17:53, 23:53)।
- 2026-12-27: AI Agent जोड़ा (`ai-agent.yml`, कोड `ai-agent` रेपो में)। Telegram कमांड `/report`, `/run bk|techglow|quiz`। नकली डेटा से टेस्ट; असली रन पर जाँच बाकी।
- 2026-12-27: AI Agent का टॉपिक प्लान बंद; फ़ेल होने का कारण, YouTube token, Gemini और मिनट की जाँच जोड़ी।
- 2026-12-27: रोज़ YouTube token जाँच जोड़ी (`yt-check.yml`)।
- 2026-12-27: Title Doctor में 7 दिन वाली जाँच जोड़ी (200 से कम views)। हर नए public वीडियो पर सवाल वाला comment (`ai-agent` रेपो का `comment_bot.py`, इसी workflow में; बंद करने को repo variable `COMMENT_BOT` = `off`)। comment तभी चलेगा जब token में `youtube.force-ssl` हो (`get_token.py` से नया token)। नकली डेटा से टेस्ट; असली रन पर जाँच बाकी।
- 2026-12-27: आखिरी तारीख अलर्ट reel जोड़ी (`last_date.py`)। तारीख `data/jobs.json` से, title और script की शुरुआत में। नकली डेटा से टेस्ट; असली रन पर जाँच बाकी।
- 2026-12-27: अच्छा चला वीडियो दोहराने वाला बॉट जोड़ा (`repost_winner.py`)। नकली डेटा से टेस्ट; असली रन पर जाँच बाकी।
- 2026-12-27: Title Doctor का 7 दिन वाला बदलाव अब सिर्फ़ रविवार (IST) को; 1, 24, 48 घंटे वाले पहले जैसे। नकली तारीखों से टेस्ट।
- 2026-12-27: Shorts का YouTube upload 2nd channel पर (`YT_TOKEN_1`, `YT_CLIENT_1`); secret न हो तो पुराने channel पर, Telegram चेतावनी के साथ। Title Doctor, comment, repost और token जाँच दोनों channel पर। नकली डेटा से टेस्ट; असली रन पर जाँच बाकी।
- 2026-12-29: Title Doctor अब "Test & Compare" वाले वीडियो को छोड़कर आगे बढ़ता है (पहले पूरा रन fail होता था)।
- 2026-12-29: Shorts पर YouTube custom thumbnail लगाना बंद (दूसरे channel पर 403 आता था, 18 बार कोशिश होती थी)। लंबे वीडियो का thumbnail पहले जैसा।
