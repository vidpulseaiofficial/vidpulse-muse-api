#!/usr/bin/env python3
"""
Muse Local Test Server — stdlib only, no pip install needed.
Run:  python server.py
Open: http://localhost:8000

API (same as VPS spec):
  POST /api/tasks                      {instruction} -> create pending task (chat UI)
  GET  /api/tasks                      -> all tasks (chat UI polling)
  GET  /api/muse/tasks/pending         -> pending tasks only (Muse poller, Bearer key)
  GET  /api/muse/pending-count         -> {"pending": N} only, public (30s hook + keep-alive)
  POST /api/muse/tasks/<id>/result     {status, result} (Muse poller, Bearer key)
  POST /api/muse/files                 {filename, content_base64} -> live public URL (Bearer key)
  GET  /files/<stored-name>            -> the uploaded file (public live link, no sandbox://)

API key: config.json -> {"api_key": "..."}  or env MUSE_API_KEY
Default test key: test-key-change-me  (change before VPS use)
"""
import base64, json, os, re, uuid, threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE = Path(__file__).parent
TASKS_FILE = BASE / "tasks.json"
FILES_DIR = BASE / "files_store"
MAX_FILE_BYTES = 10 * 1024 * 1024          # per file (free tier: 512 MB RAM)
MAX_STORE_BYTES = 200 * 1024 * 1024        # total; oldest files pruned past this
FILE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".avif": "image/avif",
    ".svg": "image/svg+xml", ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
    ".html": "text/html; charset=utf-8", ".json": "application/json",
    ".csv": "text/csv; charset=utf-8", ".zip": "application/zip",
    ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav",
}
INLINE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".svg",
               ".pdf", ".txt", ".md", ".html", ".mp4", ".mp3", ".wav"}
CONFIG_FILE = BASE / "config.json"
PORT = int(os.environ.get("PORT", "8000"))

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Muse Local Test Chat</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;background:#f6f6f4;color:#111}
header{background:#111;color:#fff;padding:14px 18px;display:flex;justify-content:space-between;align-items:center}
header h1{font-size:17px;margin:0}header span{font-size:12px;opacity:.85}
#chat{max-width:820px;margin:0 auto;padding:18px 14px 110px}
.msg{margin:10px 0;display:flex}.msg.user{justify-content:flex-end}
.bubble{max-width:78%;padding:10px 13px;border-radius:14px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
.user .bubble{background:#111;color:#fff;border-bottom-right-radius:4px}
.muse .bubble{background:#fff;border:1px solid #e3e3de;border-bottom-left-radius:4px}
.meta{font-size:11px;opacity:.65;margin-top:5px}
.badge{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;margin-left:6px;vertical-align:middle}
.pending{background:#fff3cd;border:1px solid #e6c87a}.done{background:#d9f99d;border:1px solid #a3d97a}.failed{background:#fecaca;border:1px solid #f0a3a3}
.waiting{font-style:italic;opacity:.75}
.bubble img{max-width:100%;border-radius:10px;display:block;margin:6px 0}
.bubble a{color:#2563eb;word-break:break-all}
#bar{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #e3e3de;padding:12px}
#barInner{max-width:820px;margin:0 auto}#chips{margin-bottom:8px;display:flex;gap:8px;flex-wrap:wrap}
.chip{border:1px solid #ddd;background:#fafafa;border-radius:999px;padding:6px 12px;cursor:pointer;font-size:13px}
#row{display:flex;gap:8px}#input{flex:1;padding:12px;border:1px solid #ccc;border-radius:10px;font-size:15px}
#send{padding:12px 20px;border:0;border-radius:10px;background:#111;color:#fff;font-size:15px;cursor:pointer}
</style></head><body>
<header><h1>Muse Local Test Chat</h1><span id="status">connecting...</span></header>
<div id="chat">
<div class="msg muse"><div class="bubble">Assalam-o-Alaikum Badar. Ye local test chat hai.
Neeche message bhejein, maslan hi ya mujhe HTML file bana do.
Request pending ho jayegi. Muse har 1 minute mein poll karke uthayega aur jawab yahi aayega.
<div class="meta">Note: Agar Muse poller abhi connected nahi hai to message pending hi rahega.</div></div></div>
<div id="msgs"></div></div>
<div id="bar"><div id="barInner">
<div id="chips">
<button class="chip" onclick="quick('hi')">hi</button>
<button class="chip" onclick="quick('mujhe HTML file bana do')">mujhe HTML file bana do</button>
<button class="chip" onclick="quick('ek chhoti si landing page ki HTML bana do, VidPulse AI ke liye')">VidPulse landing HTML</button>
</div>
<div id="row"><input id="input" placeholder="Message likhein... (Enter = send)" autocomplete="off">
<button id="send" onclick="sendMsg()">Send</button></div>
</div></div>
<script>
const msgsEl=document.getElementById('msgs');const inputEl=document.getElementById('input');const statusEl=document.getElementById('status');let lastJson='';
function esc(s){return (s||'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');}
function fmtResult(s){return esc(s).replace(/https?:\/\/[^\s&lt;]+/g,function(u){let tail='';while(/[.,;:!?)]$/.test(u)){tail=u.slice(-1)+tail;u=u.slice(0,-1);}
const clean=u.split('?')[0].toLowerCase();
if(/\.(png|jpe?g|webp|gif|avif|svg)$/.test(clean))return '<img src="'+u+'" alt="image"><a href="'+u+'" target="_blank" rel="noopener">'+u+'</a>'+tail;
return '<a href="'+u+'" target="_blank" rel="noopener">'+u+'</a>'+tail;});}
function fmtTime(iso){try{return new Date(iso).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});}catch(e){return '';}}
function render(tasks){const j=JSON.stringify(tasks);if(j===lastJson)return;lastJson=j;
msgsEl.innerHTML=tasks.map(t=>{const badge=t.status==='pending'?'<span class="badge pending">pending - Muse ka wait</span>':t.status==='done'?'<span class="badge done">done</span>':'<span class="badge failed">failed</span>';
const reply=t.status==='pending'?'<div class="waiting">Muse har 1 minute mein check karta hai... jawab yahi aayega.</div>':'<div>'+fmtResult(t.result||'(no result)')+'</div>';
return '<div class="msg user"><div class="bubble">'+esc(t.instruction)+'<div class="meta">'+t.id+' - '+fmtTime(t.created_at)+' '+badge+'</div></div></div>'
+'<div class="msg muse"><div class="bubble">'+reply+'<div class="meta">'+(t.completed_at?'Muse - '+fmtTime(t.completed_at):'Muse')+'</div></div></div>';}).join('');
window.scrollTo(0,document.body.scrollHeight);}
async function refresh(){try{const r=await fetch('/api/tasks');const d=await r.json();statusEl.textContent='connected - auto-refresh 3s';render(d.tasks||[]);}catch(e){statusEl.textContent='server band hai? python server.py chalayein';}}
async function sendMsg(){const text=inputEl.value.trim();if(!text)return;document.getElementById('send').disabled=true;
try{await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({instruction:text})});inputEl.value='';await refresh();}
finally{document.getElementById('send').disabled=false;inputEl.focus();}}
function quick(t){inputEl.value=t;sendMsg();}
inputEl.addEventListener('keydown',e=>{if(e.key==='Enter')sendMsg();});
refresh();setInterval(refresh,3000);
</script></body></html>"""

def load_key():
    if os.environ.get("MUSE_API_KEY"):
        return os.environ["MUSE_API_KEY"]
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("api_key", "test-key-change-me")
    except Exception:
        return "test-key-change-me"

API_KEY = load_key()
LOCK = threading.Lock()

def load_tasks():
    try:
        return json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

def save_tasks(tasks):
    TASKS_FILE.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")

def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat()

def prune_files():
    try:
        files = sorted((p for p in FILES_DIR.iterdir() if p.is_file()),
                       key=lambda p: p.stat().st_mtime)
    except Exception:
        return
    total = sum(p.stat().st_size for p in files)
    for p in files:
        if total <= MAX_STORE_BYTES:
            break
        total -= p.stat().st_size
        p.unlink(missing_ok=True)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}")

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    def check_key(self):
        auth = self.headers.get("Authorization", "")
        return auth == f"Bearer {API_KEY}"

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            data = INDEX_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/tasks":
            with LOCK:
                self.send_json(200, {"tasks": load_tasks()})
            return
        if path == "/api/muse/tasks/pending":
            if not self.check_key():
                self.send_json(401, {"error": "invalid api key"})
                return
            with LOCK:
                pending = [t for t in load_tasks() if t.get("status") == "pending"]
            self.send_json(200, {"tasks": pending})
            return
        if path == "/api/muse/pending-count":
            # Public count only (no task content) — lets Muse's 30s hook
            # detect new work and keep free hosts (Render) awake.
            with LOCK:
                count = sum(1 for t in load_tasks() if t.get("status") == "pending")
            self.send_json(200, {"pending": count})
            return
        if path == "/health":
            self.send_json(200, {"ok": True, "time": now_iso()})
            return
        if path.startswith("/files/"):
            # Public live link for an uploaded file (unguessable stored name).
            name = unquote(path[len("/files/"):])
            if not re.fullmatch(r"[a-f0-9]{16}_[A-Za-z0-9._-]+", name):
                self.send_json(404, {"error": "not found"})
                return
            target = FILES_DIR / name
            if not target.is_file():
                self.send_json(404, {"error": "file not found (server restart clears files)"})
                return
            ext = target.suffix.lower()
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", FILE_TYPES.get(ext, "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            if ext in (".html", ".svg"):
                self.send_header("Content-Security-Policy", "sandbox allow-scripts")
            if ext not in INLINE_EXTS:
                self.send_header("Content-Disposition", f'attachment; filename="{name[17:]}"')
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > 14 * 1024 * 1024:  # base64 of a 10 MB file + JSON overhead
            self.send_json(413, {"error": "file too large (max 10 MB)"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self.send_json(400, {"error": "invalid json"})
            return

        if path == "/api/tasks":
            instruction = (data.get("instruction") or "").strip()
            if not instruction:
                self.send_json(400, {"error": "instruction required"})
                return
            task = {
                "id": "task_" + uuid.uuid4().hex[:8],
                "instruction": instruction,
                "status": "pending",
                "result": None,
                "created_at": now_iso(),
                "completed_at": None,
            }
            with LOCK:
                tasks = load_tasks()
                tasks.append(task)
                save_tasks(tasks)
            self.send_json(201, {"task": task})
            return

        if path == "/api/muse/files":
            # Muse uploads an image/file, gets back a live public URL on this
            # same host, so results never carry sandbox:// links.
            if not self.check_key():
                self.send_json(401, {"error": "invalid api key"})
                return
            filename = os.path.basename((data.get("filename") or "").strip())
            ext = Path(filename).suffix.lower()
            if ext not in FILE_TYPES:
                self.send_json(400, {"error": f"file type not allowed: {ext or '(none)'}"})
                return
            try:
                content = base64.b64decode(data.get("content_base64") or "", validate=True)
            except Exception:
                self.send_json(400, {"error": "invalid base64"})
                return
            if not content:
                self.send_json(400, {"error": "empty file"})
                return
            if len(content) > MAX_FILE_BYTES:
                self.send_json(413, {"error": "file too large (max 10 MB)"})
                return
            safe = re.sub(r"[^A-Za-z0-9._-]+", "-", filename)[:80].strip("-.") or f"file{ext}"
            if not safe.lower().endswith(ext):
                safe += ext
            stored = f"{uuid.uuid4().hex[:16]}_{safe}"
            with LOCK:
                FILES_DIR.mkdir(exist_ok=True)
                (FILES_DIR / stored).write_bytes(content)
                prune_files()
            host = self.headers.get("Host", f"localhost:{PORT}")
            proto = self.headers.get("X-Forwarded-Proto") or (
                "http" if host.startswith(("localhost", "127.")) else "https")
            self.send_json(201, {"url": f"{proto}://{host}/files/{stored}",
                                 "filename": safe, "bytes": len(content)})
            return

        # POST /api/muse/tasks/<id>/result
        parts = path.strip("/").split("/")
        if len(parts) == 5 and parts[0] == "api" and parts[1] == "muse" and parts[2] == "tasks" and parts[4] == "result":
            if not self.check_key():
                self.send_json(401, {"error": "invalid api key"})
                return
            task_id = parts[3]
            status = data.get("status", "done")
            if status not in ("done", "failed"):
                self.send_json(400, {"error": "status must be done or failed"})
                return
            with LOCK:
                tasks = load_tasks()
                found = None
                for t in tasks:
                    if t.get("id") == task_id:
                        t["status"] = status
                        t["result"] = data.get("result", "")
                        t["completed_at"] = now_iso()
                        found = t
                        break
                if not found:
                    self.send_json(404, {"error": "task not found"})
                    return
                save_tasks(tasks)
            self.send_json(200, {"task": found})
            return

        self.send_json(404, {"error": "not found"})

if __name__ == "__main__":
    FILES_DIR.mkdir(exist_ok=True)
    if not TASKS_FILE.exists():
        save_tasks([])
    print(f"Muse Local Test Server running at http://localhost:{PORT}")
    print(f"API key (for Muse poller): {API_KEY}")
    print("Press Ctrl+C to stop.")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
