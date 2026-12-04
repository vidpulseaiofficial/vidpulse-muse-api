# Muse Local Test — apne computer par chalane ki guide

Ye wahi system hai jo baad mein VPS par jayega. API bilkul same hai, sirf address badlega.

## Files
- `server.py` — server + chat UI (ek hi file, koi install nahi chahiye)
- `config.json` — API key (`test-key-change-me`, VPS par change kar dein)
- `tasks.json` — saare messages yahan save hote hain

## Windows par chalana (2 minute)
1. Python install ho to theek, nahi to python.org se install kar lein (Add to PATH tick kar dein).
2. Is folder mein terminal / PowerShell kholen.
3. Chalayen:
   ```
   python server.py
   ```
4. Browser mein kholen: http://localhost:8000
5. Neeche `hi` likh kar Send kar dein. Message **pending** ho jayega.

Server band karna ho to terminal mein `Ctrl+C` dabayen.

## Muse jawab kaise dega? (zaroori baat)

Muse ki machine aap ke computer ke `localhost` ko direct nahi dekh sakti. Is liye 2 tareeqay hain:

### Tareeqa A — Abhi test ke liye (Muse Space, recommended)
Maine aap ke liye Muse ke andar bhi yehi chat bana di hai (Space). Aap wahan message bhejte ho, main har **1 minute** mein poll karke jawab wahi de deta hoon. Ye bina tunnel ke foran test ho jata hai. Local wala package VPS ke liye tayyar hai, API same hai.

### Tareeqa B — Apne computer wale server ko Muse se jorna (tunnel)
Agar aap chahte ho ke main seedha aap ke computer wale server ko poll karun to server ko internet par lana parega:
1. Server chal raha ho (`python server.py`).
2. Dusre terminal mein tunnel chalao, maslan Cloudflare Tunnel ya ngrok:
   ```
   cloudflared tunnel --url http://localhost:8000
   ```
   Ya:
   ```
   ngrok http 8000
   ```
3. Jo public URL mile (maslan `https://xxxx.trycloudflare.com`), wo mujhe bhej dein + API key secure tareeqay se dein (chat mein key mat bhejna, main secure link dunga).
4. Phir main har 1 minute mein `GET <URL>/api/muse/tasks/pending` karke task uthaunga aur `POST <URL>/api/muse/tasks/<id>/result` se jawab bhej dunga. Jawab aap ki local chat mein khud aa jayega (page har 3 second mein refresh hota hai).

Tunnel band karte hi Muse ka poll ruk jayega, koi data bahar nahi jayega.

## VPS par le jana
Yehi 3 files VPS par copy kar dein, `python server.py` ki jagah service bana lein, port 8000 ko domain ke peeche laga dein, aur `config.json` mein nayi strong API key daal dein. Muse side par sirf base URL badlega, baqi sab same rahega.

## API summary
- `POST /api/tasks` — chat UI se naya message: `{"instruction": "hi"}`
- `GET /api/tasks` — chat UI saare messages leti hai
- `GET /api/muse/tasks/pending` — Muse pending tasks leta hai (Header: `Authorization: Bearer <key>`)
- `POST /api/muse/tasks/<id>/result` — Muse jawab bhejta hai: `{"status": "done", "result": "..."}`

## Test examples
- `hi` → Muse greeting reply karega
- `mujhe HTML file bana do` → Muse HTML code bana kar result mein bhejega (chat mein code dikhega, aap copy karke .html file bana sakte ho)
- `ek chhoti si landing page ki HTML bana do, VidPulse AI ke liye` → VidPulse landing page ka HTML
