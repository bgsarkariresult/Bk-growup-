# Bk-growup-

## Backup Stock

- `Backup Stock` workflow evergreen videos ko YouTube par PRIVATE upload karta hai (stock: 9).
- Kisi time (08:07, 15:00, 20:00 IST) par naya video schedule na ho to stock video public hota hai.
- Stock poora ho to roz 15:00 par sabse purana stock video jata hai.
- 15 din se purana stock publish nahi hota.
- Token me `youtube` permission chahiye: `python get_token.py`, phir `token.json` ko secret `YOUTUBE_TOKEN` me daalein.

## Reel Bot (automatic)

- `Run Job Reel Bot` roz 3 baar khud chalta hai aur site ki `data/jobs.json` se nayi post chunta hai.
- Sirf pichhle 3 din ki post; band ho chuki vacancy chhod di jati hai. Bani hui reels `reel_history.json` me.
- Haath se chalana ho to `post_url` de sakte hain, khali chhodne par bot khud chunta hai.
