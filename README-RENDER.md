# Render.com par host karna — step by step

Yehi system Render par chalega. Code mein koi change nahi chahiye:
- Server `PORT` environment variable use karta hai (Render khud deta hai)
- `0.0.0.0` par bind hota hai
- `/health` endpoint Render health check ke liye hai
- API key `MUSE_API_KEY` environment variable se aayegi (test key public par mat rakhein)

## Deploy karna (GitHub se, sab se asaan)
1. Is folder ko ek GitHub repo mein daal dein (server.py, render.yaml, requirements.txt, config.json, tasks.json).
2. Render.com par login karein → **New → Blueprint** → apna repo select karein. Render `render.yaml` khud parh lega.
   - Ya **New → Web Service** → repo select karein → Runtime: Python, Build Command: `echo ok`, Start Command: `python server.py`, Plan: Free.
3. Environment mein `MUSE_API_KEY` set karein — ek lambi random key bana lein (maslan password generator se 32+ characters). Ye key Muse ko secure link se dein ge, chat mein mat bhejna.
4. Deploy dabayen. 2-3 minute mein URL milega, maslan `https://muse-local-test.onrender.com`
5. URL khol kar chat test karein: `hi` bhejein, pending ho jayega.
6. URL + key Muse ko dein (key secure link se). Muse har 1 minute mein poll karke jawab bhej dega.

## Zaroori limits (free plan)
- **Data reset:** Free plan ki disk temporary hai. Service restart/deploy par `tasks.json` khali ho jayega, purani chat history ud jayegi. Test ke liye theek hai. Permanent chahiye to baad mein database (Render Postgres) jor sakte hain.
- **Sleep:** Free service 15 minute khali rehne par so jati hai, pehli request par 30-60 second lag sakta hai. Muse ka 1-minute poll usay jagaye rakhega, lekin free hours (750/month) use honge.
- **Public URL:** Jo bhi URL janta hai wo chat khol sakta hai aur message bhej sakta hai. Is liye API key strong rakhein, aur URL har kisi ko mat dein. Muse ke result wale endpoint par key lazmi hai, lekin chat se naya task koi bhi bana sakta hai — test ke liye theek hai, asal use se pehle login/password jorna parega.

## Muse poller kaise chalega
- Muse: `GET <Render URL>/api/muse/tasks/pending` (Header: `Authorization: Bearer <key>`)
- Kaam run karke: `POST <Render URL>/api/muse/tasks/<id>/result` `{"status":"done","result":"..."}`
- Render par Cloudflare trycloudflare wala block nahi hona chahiye, direct API calls chalni chahiye. Deploy ke baad Muse pehle `/health` check karke confirm karega.

## Local vs Render
- Local (aap ka computer): sirf aap ke liye, tunnel chahiye, computer band to system band.
- Render: 24/7 online (free limits ke saath), koi tunnel nahi, Muse direct poll karega. Ye VPS ka free wala version samajh lein.
