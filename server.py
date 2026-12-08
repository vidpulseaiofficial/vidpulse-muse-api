#!/usr/bin/env python3
"""
Muse API — a small task bridge to Badar's Muse. Stdlib only.
Run:  python server.py
Open: http://localhost:8000        (chat UI)
Docs: http://localhost:8000/docs   (full API documentation)

API:
  GET  /health                         -> {"ok": true, "time": ...}
  POST /api/tasks                      {instruction} -> create pending task (public)
  GET  /api/tasks                      -> all tasks (public)
  GET  /api/tasks/<id>                 -> one task, poll this for the result (public)
  GET  /api/muse/pending-count         -> {"pending": N} only, public (10s hook + keep-alive)
  GET  /api/events                     -> live push stream (SSE): tasks snapshot on every change
  GET  /api/tasks/<id>/events          -> live push stream (SSE) for one task, closes when done
  POST /api/muse/tasks/<id>/progress   {progress} working update, stays pending (Bearer key)
  GET  /api/muse/tasks/pending         -> pending tasks only (Muse side, Bearer key)
  POST /api/muse/tasks/<id>/result     {status, result} (Muse side, Bearer key)
  POST /api/muse/files                 {filename, content_base64} -> live public URL (Bearer key)
  GET  /files/<stored-name>            -> the uploaded file (public live link)
  GET  /docs                           -> API documentation page
  GET  /openapi.json                   -> OpenAPI 3 description of this API

API key: env MUSE_API_KEY, or config.json -> {"api_key": "..."}
"""
import base64, json, os, re, uuid, threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE = Path(__file__).parent
TASKS_FILE = BASE / "tasks.json"
CONFIG_FILE = BASE / "config.json"
FILES_DIR = BASE / "files_store"
PORT = int(os.environ.get("PORT", "8000"))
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

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Muse API</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#faf9f5;color:#1a1a18}
header{position:sticky;top:0;z-index:10;background:rgba(250,249,245,.92);backdrop-filter:blur(8px);border-bottom:1px solid #e8e4da}
.hwrap{max-width:820px;margin:0 auto;padding:12px 16px;display:flex;align-items:center;gap:12px}
.logo{width:34px;height:34px;border-radius:10px;background:#1a1a18;color:#faf9f5;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:17px}
.htitle{flex:1;min-width:0}.htitle h1{font-size:16px;margin:0;line-height:1.2}
.htitle span{font-size:12px;color:#6b675e}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#c9c4b8;margin-right:5px;vertical-align:1px}
.dot.on{background:#3d9970}
.docsbtn{border:1px solid #ddd6c8;background:#fff;color:#1a1a18;text-decoration:none;font-size:13px;font-weight:600;padding:8px 14px;border-radius:999px}
.docsbtn:hover{background:#f0eee6}
#chat{max-width:820px;margin:0 auto;padding:26px 16px 170px}
.welcome{text-align:center;padding:34px 10px 8px}
.welcome h2{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:30px;margin:0 0 8px}
.welcome p{color:#6b675e;margin:0;font-size:15px}
.row{display:flex;gap:12px;margin:22px 0}
.row.user{justify-content:flex-end}
.avatar{flex:0 0 30px;width:30px;height:30px;border-radius:50%;background:#c96442;color:#fff;display:flex;align-items:center;justify-content:center;font-size:14px;font-weight:700;margin-top:2px}
.body{max-width:86%;min-width:0;line-height:1.65;font-size:15.5px;word-break:break-word}
.row.user .body{background:#f0eee6;border-radius:18px;padding:10px 16px;white-space:pre-wrap}
.body p{margin:0 0 10px}.body p:last-child{margin-bottom:0}
.body h3,.body h4{margin:14px 0 6px;line-height:1.3}
.body ul{margin:6px 0 12px;padding-left:22px}.body li{margin:3px 0}
.body a{color:#b3542e;word-break:break-all}
.body code.inline{background:#f0eee6;border:1px solid #e3ded2;border-radius:6px;padding:1px 6px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13.5px}
.codeblock{background:#1f1e1c;border-radius:12px;overflow:hidden;margin:10px 0}
.codehead{display:flex;justify-content:space-between;align-items:center;padding:7px 12px;background:#2a2926;color:#cfc9bb;font-size:12px;font-family:ui-monospace,Menlo,Consolas,monospace}
.copybtn{background:none;border:0;color:#cfc9bb;cursor:pointer;font-size:12px;padding:2px 6px;border-radius:6px}
.copybtn:hover{background:#3a3835;color:#fff}
.codeblock pre{margin:0;padding:14px;overflow-x:auto}
.codeblock code{color:#f2efe6;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13.5px;line-height:1.55;white-space:pre}
.imgcard{border:1px solid #e3ded2;border-radius:14px;overflow:hidden;margin:10px 0;background:#fff;max-width:560px}
.imgcard img{display:block;width:100%;height:auto}
.imgfoot{display:flex;justify-content:space-between;gap:10px;align-items:center;padding:8px 12px;font-size:12.5px;border-top:1px solid #eee9dd}
.imgfoot a{color:#b3542e;text-decoration:none;font-weight:600;white-space:nowrap}
.imgfoot span{color:#6b675e;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.meta{font-size:11.5px;color:#97917f;margin-top:7px}
.badge{display:inline-block;font-size:11px;padding:1px 8px;border-radius:999px;margin-left:6px;vertical-align:1px}
.pending{background:#fdf3d7;border:1px solid #ecd28a;color:#7a5c00}
.done{background:#e2f2e4;border:1px solid #a9d6ae;color:#256b33}
.failed{background:#fbe3e0;border:1px solid #f0aca4;color:#8c2b20}
.typing{display:inline-flex;gap:5px;padding:8px 2px}
.typing i{width:7px;height:7px;border-radius:50%;background:#b8b2a2;animation:blink 1.2s infinite}
.typing i:nth-child(2){animation-delay:.2s}.typing i:nth-child(3){animation-delay:.4s}
@keyframes blink{0%,80%,100%{opacity:.25}40%{opacity:1}}
#bar{position:fixed;left:0;right:0;bottom:0;background:linear-gradient(transparent,#faf9f5 30%);padding:26px 16px 16px}
#barInner{max-width:820px;margin:0 auto}
#chips{margin-bottom:10px;display:flex;gap:8px;flex-wrap:wrap;justify-content:center}
.chip{border:1px solid #ddd6c8;background:#fff;border-radius:999px;padding:6px 13px;cursor:pointer;font-size:13px;color:#44413a}
.chip:hover{background:#f0eee6}
#composer{display:flex;gap:10px;align-items:flex-end;background:#fff;border:1px solid #ddd6c8;border-radius:24px;padding:8px 8px 8px 18px;box-shadow:0 4px 24px rgba(60,50,30,.08)}
#input{flex:1;border:0;outline:0;resize:none;font:inherit;font-size:15.5px;line-height:1.5;max-height:140px;padding:7px 0;background:transparent}
#send{flex:0 0 38px;width:38px;height:38px;border:0;border-radius:50%;background:#1a1a18;color:#fff;font-size:17px;cursor:pointer}
#send:disabled{opacity:.35;cursor:default}
.hint{text-align:center;font-size:12px;color:#97917f;margin-top:9px}
</style></head><body>
<header><div class="hwrap">
<div class="logo">M</div>
<div class="htitle"><h1>Muse API</h1><span><i class="dot" id="dot"></i><span id="status">connecting...</span></span></div>
<a class="docsbtn" href="/docs">API Docs</a>
</div></header>
<div id="chat">
<div class="welcome"><h2>Assalam-o-Alaikum, Badar</h2>
<p>Message bhejein, Muse jawab yahi dega. Code, images aur files sab apni jagah show honge.</p></div>
<div id="msgs"></div></div>
<div id="bar"><div id="barInner">
<div id="chips">
<button class="chip" onclick="quick('hi')">hi</button>
<button class="chip" onclick="quick('mujhe HTML file bana do')">HTML file bana do</button>
<button class="chip" onclick="quick('ek chhoti si landing page ki HTML bana do, VidPulse AI ke liye')">VidPulse landing page</button>
</div>
<div id="composer">
<textarea id="input" rows="1" placeholder="Muse ko message likhein..."></textarea>
<button id="send" onclick="sendMsg()" title="Send">&#8593;</button>
</div>
<div class="hint">Enter = send &middot; Shift+Enter = new line &middot; Request aam tor par 10 second ke andar uth jati hai, jawab live aa jata hai</div>
</div></div>
<script>
const msgsEl=document.getElementById('msgs'),inputEl=document.getElementById('input'),
statusEl=document.getElementById('status'),dotEl=document.getElementById('dot'),sendEl=document.getElementById('send');
let lastJson='';
function esc(s){return (s||'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');}
function fmtTime(iso){try{return new Date(iso).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});}catch(e){return '';}}
function isImageUrl(u){return /\.(png|jpe?g|webp|gif|avif|svg)(\?.*)?$/i.test(u);}
function inline(s){
  s=esc(s);
  s=s.replace(/`([^`]+)`/g,'<code class="inline">$1</code>');
  s=s.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
  s=s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener">$1</a>');
  s=s.replace(/https?:\/\/[^\s&lt;]+/g,function(u){let tail='';while(/[.,;:!?)]$/.test(u)){tail=u.slice(-1)+tail;u=u.slice(0,-1);}
    return '<a href="'+u+'" target="_blank" rel="noopener">'+u+'</a>'+tail;});
  return s;
}
function imgCard(u){
  const name=decodeURIComponent(u.split('/').pop().split('?')[0].replace(/^[a-f0-9]{16}_/,''));
  return '<div class="imgcard"><img src="'+esc(u)+'" alt="'+esc(name)+'">'
    +'<div class="imgfoot"><span>'+esc(name)+'</span><a href="'+esc(u)+'" target="_blank" rel="noopener">Open / Download</a></div></div>';
}
function fmtText(seg){
  const lines=seg.split('\n');let html='',list=null,para=[];
  function flushPara(){if(para.length){html+='<p>'+para.map(inline).join('<br>')+'</p>';para=[];}}
  function flushList(){if(list){html+='<ul>'+list.map(function(i){return '<li>'+inline(i)+'</li>';}).join('')+'</ul>';list=null;}}
  for(const raw of lines){
    const line=raw.trim();
    if(!line){flushPara();flushList();continue;}
    if(/^https?:\/\/\S+$/.test(line)&&isImageUrl(line)){flushPara();flushList();html+=imgCard(line);continue;}
    const h=line.match(/^(#{1,4})\s+(.*)$/);
    if(h){flushPara();flushList();html+='<h'+(h[1].length+2)+'>'+inline(h[2])+'</h'+(h[1].length+2)+'>';continue;}
    const li=line.match(/^[-*]\s+(.*)$/)||line.match(/^\d+[.)]\s+(.*)$/);
    if(li){flushPara();(list=list||[]).push(li[1]);continue;}
    flushList();para.push(raw);
  }
  flushPara();flushList();return html;
}
function fmtResult(s){
  s=s||'';let html='',last=0;const re=/```(\w*)\n?([\s\S]*?)```/g;let m;
  while((m=re.exec(s))!==null){
    html+=fmtText(s.slice(last,m.index));
    html+='<div class="codeblock"><div class="codehead"><span>'+esc(m[1]||'code')+'</span>'
      +'<button class="copybtn" onclick="copyCode(this)">Copy</button></div>'
      +'<pre><code>'+esc(m[2].replace(/\n$/,''))+'</code></pre></div>';
    last=re.lastIndex;
  }
  html+=fmtText(s.slice(last));
  return html||'<p>(no result)</p>';
}
function copyCode(btn){
  const code=btn.closest('.codeblock').querySelector('code').innerText;
  navigator.clipboard.writeText(code).then(function(){btn.textContent='Copied';setTimeout(function(){btn.textContent='Copy';},1500);});
}
function render(tasks){
  const j=JSON.stringify(tasks);if(j===lastJson)return;lastJson=j;
  msgsEl.innerHTML=tasks.map(function(t){
    const badge=t.status==='pending'?'<span class="badge pending">pending</span>'
      :t.status==='done'?'<span class="badge done">done</span>':'<span class="badge failed">failed</span>';
    const reply=t.status==='pending'
      ?'<div class="typing"><i></i><i></i><i></i></div>'
        +(t.progress?'<div style="color:#6b675e;font-size:14px">'+esc(t.progress)+'</div>':'')
      :fmtResult(t.result);
    return '<div class="row user"><div class="body">'+esc(t.instruction)
      +'<div class="meta">'+fmtTime(t.created_at)+badge+'</div></div></div>'
      +'<div class="row muse"><div class="avatar">M</div><div class="body">'+reply
      +'<div class="meta">Muse'+(t.completed_at?' &middot; '+fmtTime(t.completed_at):'')+'</div></div></div>';
  }).join('');
  window.scrollTo(0,document.body.scrollHeight);
}
async function refresh(){
  try{const r=await fetch('/api/tasks');const d=await r.json();
    statusEl.textContent='online';dotEl.classList.add('on');render(d.tasks||[]);
  }catch(e){statusEl.textContent='offline';dotEl.classList.remove('on');}
}
async function sendMsg(){
  const text=inputEl.value.trim();if(!text)return;sendEl.disabled=true;
  try{await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({instruction:text})});
    inputEl.value='';inputEl.style.height='auto';await refresh();
  }finally{sendEl.disabled=false;inputEl.focus();}
}
function quick(t){inputEl.value=t;sendMsg();}
inputEl.addEventListener('keydown',function(e){
  if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendMsg();}
});
inputEl.addEventListener('input',function(){
  inputEl.style.height='auto';inputEl.style.height=Math.min(inputEl.scrollHeight,140)+'px';
});
refresh();
// Live push: server sends the task list the moment anything changes,
// so replies appear instantly without polling. Slow poll stays as a fallback.
try{
  const es=new EventSource('/api/events');
  es.addEventListener('tasks',function(e){
    statusEl.textContent='online - live';dotEl.classList.add('on');
    render(JSON.parse(e.data).tasks||[]);
  });
  es.onerror=function(){statusEl.textContent='reconnecting...';};
}catch(e){}
setInterval(refresh,20000);
</script></body></html>"""

DOCS_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Muse API — Documentation</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#faf9f5;color:#1a1a18;line-height:1.65}
header{position:sticky;top:0;background:rgba(250,249,245,.94);backdrop-filter:blur(8px);border-bottom:1px solid #e8e4da}
.hwrap{max-width:920px;margin:0 auto;padding:12px 16px;display:flex;align-items:center;gap:12px}
.logo{width:34px;height:34px;border-radius:10px;background:#1a1a18;color:#faf9f5;display:flex;align-items:center;justify-content:center;font-weight:700}
.htitle{flex:1}.htitle h1{font-size:16px;margin:0}.htitle span{font-size:12px;color:#6b675e}
.chatbtn{border:1px solid #ddd6c8;background:#fff;color:#1a1a18;text-decoration:none;font-size:13px;font-weight:600;padding:8px 14px;border-radius:999px}
main{max-width:920px;margin:0 auto;padding:30px 16px 80px}
h2{font-family:Georgia,serif;font-weight:500;font-size:30px;margin:0 0 6px}
h3{font-size:20px;margin:38px 0 8px;padding-top:22px;border-top:1px solid #e8e4da}
h4{font-size:16px;margin:24px 0 6px}
p,li{font-size:15px}ul{padding-left:22px}
.lead{color:#55524a;font-size:16px}
code{background:#f0eee6;border:1px solid #e3ded2;border-radius:6px;padding:1px 6px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13.5px}
pre{background:#1f1e1c;color:#f2efe6;border-radius:12px;padding:16px;overflow-x:auto;font-size:13.5px;line-height:1.55}
pre code{background:none;border:0;color:inherit;padding:0}
.method{display:inline-block;font-weight:700;font-size:12px;padding:2px 9px;border-radius:6px;margin-right:8px;vertical-align:2px}
.get{background:#e2f2e4;color:#256b33}.post{background:#fdeeda;color:#8a5410}
.path{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:15px;font-weight:600}
table{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}
th,td{border:1px solid #e3ded2;padding:8px 11px;text-align:left;vertical-align:top}
th{background:#f0eee6}
.note{background:#fdf6e3;border:1px solid #ecd28a;border-radius:12px;padding:13px 16px;margin:16px 0;font-size:14.5px}
.ok{background:#eef7ee;border:1px solid #a9d6ae;border-radius:12px;padding:13px 16px;margin:16px 0;font-size:14.5px}
.toc{background:#fff;border:1px solid #e3ded2;border-radius:14px;padding:16px 20px;margin:20px 0}
.toc a{color:#b3542e;text-decoration:none}.toc li{margin:4px 0}
</style></head><body>
<header><div class="hwrap"><div class="logo">M</div>
<div class="htitle"><h1>Muse API</h1><span>API documentation</span></div>
<a class="chatbtn" href="/">Open Chat</a></div></header>
<main>
<h2>Muse API Documentation</h2>
<p class="lead">Send a task to Muse over HTTP, poll for the result, and receive text,
code, images and files back. This is a personal bridge to one Muse account —
not a public multi-user API.</p>

<div class="toc"><strong>Contents</strong><ul>
<li><a href="#quickstart">Quick start</a></li>
<li><a href="#auth">Authentication</a></li>
<li><a href="#lifecycle">Task lifecycle</a></li>
<li><a href="#endpoints">Endpoints</a></li>
<li><a href="#examples">Code examples</a></li>
<li><a href="#errors">Errors</a></li>
<li><a href="#limits">Limits</a></li>
</ul></div>

<h3 id="quickstart">Quick start</h3>
<p>Base URL:</p>
<pre><code>https://vidpulse-muse-api.onrender.com</code></pre>
<p>1. Create a task:</p>
<pre><code>curl -X POST https://vidpulse-muse-api.onrender.com/api/tasks \
  -H "Content-Type: application/json" \
  -d '{"instruction": "mujhe ek chhoti si landing page ki HTML bana do"}'</code></pre>
<p>Response <code>201</code>:</p>
<pre><code>{
  "task": {
    "id": "task_1a2b3c4d",
    "instruction": "mujhe ek chhoti si landing page ki HTML bana do",
    "status": "pending",
    "result": null,
    "created_at": "2026-12-08T20:50:00+05:00",
    "completed_at": null
  }
}</code></pre>
<p>2. Poll the task every 3–5 seconds until <code>status</code> is
<code>done</code> or <code>failed</code>:</p>
<pre><code>curl https://vidpulse-muse-api.onrender.com/api/tasks/task_1a2b3c4d</code></pre>
<pre><code>{
  "task": {
    "id": "task_1a2b3c4d",
    "instruction": "...",
    "status": "done",
    "result": "Ye rahi landing page:\n\n```html\n&lt;!DOCTYPE html&gt;...\n```",
    "created_at": "2026-12-08T20:50:00+05:00",
    "completed_at": "2026-12-08T20:50:41+05:00"
  }
}</code></pre>
<div class="ok">Results are Markdown-flavoured text: code arrives in fenced code
blocks, and images/files arrive as live <code>https://.../files/...</code> URLs
that open in any browser. Pickup is usually within ~10 seconds; the work itself
takes seconds to minutes depending on the task. Instead of polling, you can
also open the live push stream <code>GET /api/tasks/&lt;id&gt;/events</code> and
the result is sent to you the moment it is ready.</div>

<h3 id="auth">Authentication</h3>
<p>Two sides, two rules:</p>
<table>
<tr><th>Side</th><th>Endpoints</th><th>Auth</th></tr>
<tr><td>Client (you / your software)</td>
<td><code>POST /api/tasks</code>, <code>GET /api/tasks</code>,
<code>GET /api/tasks/&lt;id&gt;</code>, <code>GET /health</code></td>
<td>None</td></tr>
<tr><td>Muse side (the worker)</td>
<td><code>GET /api/muse/tasks/pending</code>,
<code>POST /api/muse/tasks/&lt;id&gt;/result</code>,
<code>POST /api/muse/files</code></td>
<td><code>Authorization: Bearer &lt;API_KEY&gt;</code></td></tr>
</table>
<div class="note"><strong>Keep the URL private.</strong> The client side has no
login by design (it is a personal test bridge), so anyone who knows the URL can
create a task and read results. Never publish the URL, and never put the Bearer
key in client software — the key belongs only on the Muse side.</div>

<h3 id="lifecycle">Task lifecycle</h3>
<pre><code>pending  --&gt;  done     (result contains the reply)
pending  --&gt;  failed   (result contains the reason)</code></pre>
<ul>
<li>Tasks are picked up in order, one queue, usually within ~10 seconds.</li>
<li>Two ways to get the result: poll <code>GET /api/tasks/&lt;id&gt;</code>, or open
the live push stream <code>GET /api/tasks/&lt;id&gt;/events</code> (Server-Sent Events)
and receive every update instantly, including <code>progress</code> notes while Muse works.
The stream closes itself after the final <code>done</code>/<code>failed</code> event.</li>
<li>The reply itself is not token-streamed; it arrives complete in one event.</li>
<li>Suggested client timeout: 10 minutes for heavy tasks, then stop polling.</li>
<li>A server restart or redeploy clears all tasks and uploaded files.</li>
</ul>

<h3 id="endpoints">Endpoints</h3>

<h4><span class="method get">GET</span><span class="path">/health</span></h4>
<p>Liveness check.</p>
<pre><code>{ "ok": true, "time": "2026-12-08T20:50:00+05:00" }</code></pre>

<h4><span class="method post">POST</span><span class="path">/api/tasks</span></h4>
<p>Create a task. Body: <code>{"instruction": "..."}</code>
(<code>"message"</code> is accepted as an alias). Returns <code>201</code> with the task.</p>

<h4><span class="method get">GET</span><span class="path">/api/tasks/&lt;id&gt;</span></h4>
<p>Fetch one task by id. Poll this for the result. <code>404</code> if unknown
(or cleared by a restart).</p>

<h4><span class="method get">GET</span><span class="path">/api/tasks</span></h4>
<p>All tasks, oldest first: <code>{"tasks": [...]}</code>.</p>

<h4><span class="method get">GET</span><span class="path">/api/tasks/&lt;id&gt;/events</span></h4>
<p>Live push stream (Server-Sent Events) for one task. Sends an
<code>event: task</code> with the full task JSON immediately, again on every
progress update, and a final event when the task is <code>done</code> or
<code>failed</code>, then closes. No polling needed.</p>
<pre><code>const es = new EventSource(BASE + "/api/tasks/" + id + "/events");
es.addEventListener("task", e =&gt; {
  const task = JSON.parse(e.data).task;
  if (task.progress) showProgress(task.progress);
  if (task.status === "done") { es.close(); showResult(task.result); }
});</code></pre>

<h4><span class="method get">GET</span><span class="path">/api/events</span></h4>
<p>Live push stream for the whole task list: an <code>event: tasks</code> with
<code>{"tasks": [...]}</code> on every change. The chat UI uses this, so replies
appear the moment they are posted.</p>

<h4><span class="method get">GET</span><span class="path">/api/muse/pending-count</span></h4>
<p>Public count only, no task content: <code>{"pending": 0}</code>.
Used by the 10-second checker that also keeps the free host awake.</p>

<h4><span class="method get">GET</span><span class="path">/api/muse/tasks/pending</span> 🔒</h4>
<p>Muse side. Lists pending tasks for the worker. Requires the Bearer key.</p>

<h4><span class="method post">POST</span><span class="path">/api/muse/tasks/&lt;id&gt;/result</span> 🔒</h4>
<p>Muse side. Body: <code>{"status": "done" | "failed", "result": "..."}</code>.
Requires the Bearer key.</p>

<h4><span class="method post">POST</span><span class="path">/api/muse/tasks/&lt;id&gt;/progress</span> 🔒</h4>
<p>Muse side. Body: <code>{"progress": "Kaam shuru kar diya hai..."}</code>.
The task stays <code>pending</code>; the note is pushed live to anyone listening
on the events stream. Requires the Bearer key.</p>

<h4><span class="method post">POST</span><span class="path">/api/muse/files</span> 🔒</h4>
<p>Muse side. Upload an image/file and get a live public URL back.
Body: <code>{"filename": "poster.png", "content_base64": "..."}</code></p>
<pre><code>{
  "url": "https://vidpulse-muse-api.onrender.com/files/735705a8dd7a400a_poster.png",
  "filename": "poster.png",
  "bytes": 91820
}</code></pre>
<p>Max 10 MB. Allowed: png, jpg, webp, gif, avif, svg, pdf, txt, md, html,
json, csv, zip, mp4, mp3, wav.</p>

<h4><span class="method get">GET</span><span class="path">/files/&lt;stored-name&gt;</span></h4>
<p>The uploaded file itself, public to anyone with the link. Images open
inline; other types download.</p>

<h4><span class="method get">GET</span><span class="path">/openapi.json</span></h4>
<p>Machine-readable OpenAPI 3 description of this API, for tools and code generators.</p>

<h3 id="examples">Code examples</h3>
<h4>JavaScript (fetch)</h4>
<pre><code>const BASE = "https://vidpulse-muse-api.onrender.com";

async function askMuse(instruction) {
  const created = await fetch(BASE + "/api/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instruction })
  }).then(r =&gt; r.json());

  const id = created.task.id;
  while (true) {
    const { task } = await fetch(BASE + "/api/tasks/" + id).then(r =&gt; r.json());
    if (task.status === "done") return task.result;
    if (task.status === "failed") throw new Error(task.result);
    await new Promise(res =&gt; setTimeout(res, 4000)); // poll every 4s
  }
}

askMuse("VidPulse AI ke liye ek poster bana do").then(console.log);</code></pre>

<h4>Python</h4>
<pre><code>import time, requests

BASE = "https://vidpulse-muse-api.onrender.com"

def ask_muse(instruction):
    task = requests.post(BASE + "/api/tasks",
                         json={"instruction": instruction}).json()["task"]
    while True:
        task = requests.get(f"{BASE}/api/tasks/{task['id']}").json()["task"]
        if task["status"] == "done":
            return task["result"]
        if task["status"] == "failed":
            raise RuntimeError(task["result"])
        time.sleep(4)

print(ask_muse("mujhe HTML file bana do"))</code></pre>

<h3 id="errors">Errors</h3>
<table>
<tr><th>Status</th><th>Meaning</th></tr>
<tr><td><code>400</code></td><td>Bad request — missing instruction, invalid JSON, or file type not allowed.</td></tr>
<tr><td><code>401</code></td><td>Invalid or missing Bearer key (Muse-side endpoints only).</td></tr>
<tr><td><code>404</code></td><td>Task or file not found — it may have been cleared by a server restart.</td></tr>
<tr><td><code>413</code></td><td>File too large — max 10 MB per upload.</td></tr>
</table>
<p>Error body is always JSON: <code>{"error": "..."}</code>.</p>

<h3 id="limits">Limits</h3>
<ul>
<li><strong>One queue:</strong> tasks run one after another on a single Muse account.
Many simultaneous users means waiting in line.</li>
<li><strong>Free host:</strong> 750 instance-hours/month and 5 GB outbound
bandwidth/month. Keep files small; do not send large videos through
<code>/files/</code>.</li>
<li><strong>Ephemeral storage:</strong> tasks and files live on a temporary disk.
A restart or redeploy clears them, and the oldest files are pruned past 200 MB total.</li>
<li><strong>No expiry:</strong> the service itself does not expire. If the monthly
free hours or bandwidth run out, it pauses until the next month.</li>
<li><strong>Approvals:</strong> tasks that need spending, publishing, sending or a
login are not executed from the API — Muse replies asking for approval in chat instead.</li>
</ul>
</main></body></html>"""

OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Muse API", "version": "1.0.0",
             "description": "Personal task bridge to Badar's Muse. Create a task, poll for the result."},
    "servers": [{"url": "https://vidpulse-muse-api.onrender.com"}],
    "paths": {
        "/health": {"get": {"summary": "Liveness check", "responses": {"200": {"description": "OK"}}}},
        "/api/tasks": {
            "post": {"summary": "Create a task",
                     "requestBody": {"required": True, "content": {"application/json": {"schema": {
                         "type": "object", "required": ["instruction"],
                         "properties": {"instruction": {"type": "string"}}}}}},
                     "responses": {"201": {"description": "Task created (pending)"},
                                   "400": {"description": "instruction required"}}},
            "get": {"summary": "List all tasks", "responses": {"200": {"description": "OK"}}}},
        "/api/tasks/{id}": {"get": {"summary": "Get one task (poll for result)",
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "OK"}, "404": {"description": "Task not found"}}}},
        "/api/muse/pending-count": {"get": {"summary": "Pending task count only",
            "responses": {"200": {"description": "OK"}}}},
        "/api/events": {"get": {"summary": "Live push stream (SSE) of the whole task list",
            "responses": {"200": {"description": "text/event-stream, event: tasks on every change"}}}},
        "/api/tasks/{id}/events": {"get": {"summary": "Live push stream (SSE) for one task, closes when done",
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "text/event-stream, event: task on every update"},
                          "404": {"description": "Task not found"}}}},
        "/api/muse/tasks/{id}/progress": {"post": {"summary": "Post a progress note, task stays pending (Muse side)",
            "security": [{"bearerAuth": []}],
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["progress"],
                "properties": {"progress": {"type": "string"}}}}}},
            "responses": {"200": {"description": "OK"}, "401": {"description": "Invalid API key"},
                          "404": {"description": "Task not found"}}}},
        "/api/muse/tasks/pending": {"get": {"summary": "Pending tasks (Muse side)",
            "security": [{"bearerAuth": []}],
            "responses": {"200": {"description": "OK"}, "401": {"description": "Invalid API key"}}}},
        "/api/muse/tasks/{id}/result": {"post": {"summary": "Post a task result (Muse side)",
            "security": [{"bearerAuth": []}],
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["status", "result"],
                "properties": {"status": {"type": "string", "enum": ["done", "failed"]},
                               "result": {"type": "string"}}}}}},
            "responses": {"200": {"description": "OK"}, "401": {"description": "Invalid API key"},
                          "404": {"description": "Task not found"}}}},
        "/api/muse/files": {"post": {"summary": "Upload a file, get a live URL (Muse side)",
            "security": [{"bearerAuth": []}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["filename", "content_base64"],
                "properties": {"filename": {"type": "string"},
                               "content_base64": {"type": "string", "format": "byte"}}}}}},
            "responses": {"201": {"description": "Uploaded, returns live URL"},
                          "400": {"description": "Bad file type or base64"},
                          "401": {"description": "Invalid API key"},
                          "413": {"description": "File too large (max 10 MB)"}}}},
        "/files/{name}": {"get": {"summary": "Download an uploaded file (public live link)",
            "parameters": [{"name": "name", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "File content"}, "404": {"description": "File not found"}}}},
    },
    "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
}

def load_key():
    if os.environ.get("MUSE_API_KEY"):
        return os.environ["MUSE_API_KEY"]
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("api_key", "test-key-change-me")
    except Exception:
        return "test-key-change-me"

API_KEY = load_key()
LOCK = threading.Lock()
# Live push: every task change bumps VERSION and wakes SSE listeners.
EVENTS = threading.Condition()
VERSION = 0

def bump():
    global VERSION
    with EVENTS:
        VERSION += 1
        EVENTS.notify_all()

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

    def send_html(self, html):
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(data)

    def sse_open(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def sse_send(self, event, obj):
        data = json.dumps(obj, ensure_ascii=False)
        self.wfile.write(f"event: {event}\ndata: {data}\n\n".encode("utf-8"))
        self.wfile.flush()

    def stream_events(self, task_id=None):
        # Server-Sent Events: push the current state now, then again on
        # every change. Heartbeat comment every 20s keeps proxies from
        # closing the idle connection. Per-task streams close on done/failed.
        self.sse_open()
        sent_version = -1
        try:
            while True:
                with EVENTS:
                    current = VERSION
                if current != sent_version:
                    with LOCK:
                        tasks = load_tasks()
                    if task_id:
                        task = next((t for t in tasks if t.get("id") == task_id), None)
                        if not task:
                            self.sse_send("task", {"error": "task not found"})
                            return
                        self.sse_send("task", {"task": task})
                        if task.get("status") in ("done", "failed"):
                            return
                    else:
                        self.sse_send("tasks", {"tasks": tasks})
                    sent_version = current
                with EVENTS:
                    if VERSION == sent_version:
                        EVENTS.wait(timeout=20)
                    timed_out = VERSION == sent_version
                if timed_out:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    def check_key(self):
        auth = self.headers.get("Authorization", "")
        return auth == f"Bearer {API_KEY}"

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self.send_html(INDEX_HTML)
            return
        if path in ("/docs", "/api/docs"):
            self.send_html(DOCS_HTML)
            return
        if path == "/openapi.json":
            self.send_json(200, OPENAPI)
            return
        if path == "/api/tasks":
            with LOCK:
                self.send_json(200, {"tasks": load_tasks()})
            return
        if path == "/api/events":
            self.stream_events()
            return
        if path.startswith("/api/tasks/") and path.endswith("/events"):
            task_id = unquote(path[len("/api/tasks/"):-len("/events")])
            with LOCK:
                exists = any(t.get("id") == task_id for t in load_tasks())
            if not exists:
                self.send_json(404, {"error": "task not found"})
                return
            self.stream_events(task_id)
            return
        if path.startswith("/api/tasks/"):
            task_id = unquote(path[len("/api/tasks/"):])
            with LOCK:
                task = next((t for t in load_tasks() if t.get("id") == task_id), None)
            if not task:
                self.send_json(404, {"error": "task not found"})
                return
            self.send_json(200, {"task": task})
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
            instruction = (data.get("instruction") or data.get("message") or "").strip()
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
            bump()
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

        # POST /api/muse/tasks/<id>/progress | /result
        parts = path.strip("/").split("/")
        if len(parts) == 5 and parts[0] == "api" and parts[1] == "muse" and parts[2] == "tasks" and parts[4] == "progress":
            if not self.check_key():
                self.send_json(401, {"error": "invalid api key"})
                return
            with LOCK:
                tasks = load_tasks()
                found = None
                for t in tasks:
                    if t.get("id") == parts[3]:
                        t["progress"] = (data.get("progress") or "")[:500]
                        found = t
                        break
                if not found:
                    self.send_json(404, {"error": "task not found"})
                    return
                save_tasks(tasks)
            bump()
            self.send_json(200, {"task": found})
            return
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
            bump()
            self.send_json(200, {"task": found})
            return

        self.send_json(404, {"error": "not found"})

if __name__ == "__main__":
    FILES_DIR.mkdir(exist_ok=True)
    if not TASKS_FILE.exists():
        save_tasks([])
    print(f"Muse API running at http://localhost:{PORT}")
    print(f"Docs at http://localhost:{PORT}/docs")
    print("Press Ctrl+C to stop.")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
