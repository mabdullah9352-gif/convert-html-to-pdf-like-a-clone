from __future__ import annotations

import os
import re
import uuid
import time
import shutil
import zipfile
import threading
from pathlib import Path
import tempfile
from datetime import datetime, timezone
from urllib.parse import quote

from flask import (
    Flask, request, send_file, send_from_directory, render_template_string,
    abort, jsonify,
)
from werkzeug.utils import secure_filename
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# Render's filesystem is ephemeral. All job data lives under /tmp and is
# deleted automatically after the download window; nothing is persisted.
WORK_DIR = Path(tempfile.gettempdir()) / "cvflow-jobs"
WORK_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 150 * 1024 * 1024
app.config["MAX_FORM_MEMORY_SIZE"] = 10 * 1024 * 1024

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.RLock()
MAX_FILES_PER_BATCH = 30
MAX_PDF_HEIGHT = 18000

PAGE = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#fff7f5"><title>CVFLOW — HTML to PDF Studio</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Space+Grotesk:wght@400;500;600;700&display=swap');
:root{--ink:#27232a;--muted:#77717a;--red:#ed4052;--line:#f1d9d8;--green:#16845d;--sans:'DM Sans',Arial,sans-serif;--display:'Space Grotesk',Arial,sans-serif}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;min-height:100vh;color:var(--ink);font-family:var(--sans);background:radial-gradient(ellipse at 8% 0%,#ffe0dd 0,transparent 34%),radial-gradient(ellipse at 96% 10%,#fff0dc 0,transparent 28%),linear-gradient(145deg,#fffaf8,#fff 56%,#fff7f5);overflow-x:hidden}
body:before{content:"";position:fixed;inset:0;pointer-events:none;opacity:.25;background-image:radial-gradient(#f0b9b6 .7px,transparent .7px);background-size:18px 18px;mask-image:linear-gradient(to bottom,#000,transparent 78%)}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-7px)}}@keyframes enter{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}@keyframes shimmer{to{background-position:200% center}}@keyframes shimmerbar{to{transform:translateX(100%)}}
.shell{width:min(1080px,calc(100% - 36px));margin:0 auto;padding:22px 0 45px;position:relative;z-index:1}.topbar{height:48px;display:flex;align-items:center;justify-content:space-between;margin-bottom:28px}.brand{display:flex;align-items:center;gap:10px;font:700 14px var(--display);letter-spacing:-.03em}.brandmark{width:34px;height:34px;border-radius:11px;display:grid;place-items:center;color:white;background:linear-gradient(135deg,var(--red),#ff8990);box-shadow:0 6px 18px #ed405233;font-size:18px}.brand small{font:700 9px var(--sans);letter-spacing:.16em;color:var(--red);margin-left:4px}.local{display:flex;align-items:center;gap:8px;font-size:11px;font-weight:700;color:#77717a;background:#fff;border:1px solid var(--line);padding:8px 12px;border-radius:30px}.dot{width:7px;height:7px;background:#22a879;border-radius:50%;box-shadow:0 0 0 4px #22a87920}
.hero{display:grid;grid-template-columns:1.25fr .75fr;gap:24px;align-items:center;margin-bottom:22px;animation:enter .55s both}.eyebrow{display:inline-flex;align-items:center;gap:8px;color:var(--red);font-size:10px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;background:#fff0ef;border:1px solid #ffd8d6;padding:7px 10px;border-radius:30px}h1{font:700 clamp(36px,5.4vw,58px)/1.02 var(--display);letter-spacing:-.065em;margin:14px 0 12px}h1 span{background:linear-gradient(90deg,#e83e51,#ff7b76,#e83e51);background-size:200% auto;background-clip:text;-webkit-background-clip:text;color:transparent;animation:shimmer 6s linear infinite}.sub{max-width:590px;color:#716a72;font-size:13px;line-height:1.7;margin:0}.hero-art{height:150px;display:grid;place-items:center;position:relative}.sheet{width:105px;height:128px;border-radius:13px;background:#fff;border:1px solid #f3d7d4;box-shadow:0 18px 36px #a84a4a18;transform:rotate(7deg);position:relative;padding:19px 14px;animation:float 4.5s ease-in-out infinite}.sheet:before{content:"";position:absolute;top:17px;left:14px;width:29px;height:29px;border-radius:50%;background:linear-gradient(135deg,#ffd2cc,#f07879)}.sheet:after{content:"";position:absolute;top:23px;left:51px;width:34px;height:5px;border-radius:5px;background:#f2a5a0;box-shadow:0 12px 0 #f4d1ce,-37px 39px 0 -1px #ed4052,0 42px 0 #f1d9d8,0 53px 0 #f1d9d8,0 64px 0 #f1d9d8}.spark{position:absolute;color:var(--red);font-size:24px;filter:drop-shadow(0 3px 8px #ed405255)}.spark.a{top:9px;right:25%}.spark.b{bottom:5px;left:24%;font-size:17px}
.workspace{background:rgba(255,255,255,.94);border:1px solid #f1d9d8;border-radius:24px;box-shadow:0 18px 55px rgba(111,44,48,.10);overflow:hidden;animation:enter .65s .08s both}.workhead{padding:16px 22px;border-bottom:1px solid #f7e9e7;display:flex;justify-content:space-between;align-items:center;gap:10px}.worktitle{font:700 13px var(--display)}.step{font-size:10px;color:#a39aa0;font-weight:700;letter-spacing:.08em}.workbody{padding:19px 22px 21px}
.dropzone{min-height:164px;border:1.5px dashed #f0a6a7;border-radius:18px;background:linear-gradient(135deg,#fff8f7,#fff1ef);display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:19px;cursor:pointer;position:relative;overflow:hidden;transition:.22s ease}.dropzone:hover,.dropzone.drag{border-color:var(--red);background:#ffedeb;transform:translateY(-2px);box-shadow:0 12px 30px #ed405218}.uploadicon{width:44px;height:44px;border-radius:14px;display:grid;place-items:center;background:linear-gradient(135deg,#ed4052,#ff8585);color:white;font-size:22px;margin-bottom:10px;box-shadow:0 7px 18px #ed405233}.dropmain{font:700 16px var(--display)}.dropmain em{font-style:normal;color:var(--red);text-decoration:underline;text-underline-offset:3px}.dropsub{font-size:11px;color:#82777d;margin-top:6px}.dropmeta{font-size:9px;color:#a89ba0;margin-top:11px;font-weight:700;letter-spacing:.1em}input[type=file]{display:none}
.actionrow{display:flex;align-items:center;gap:12px;justify-content:space-between;margin-top:13px}.primary{border:0;border-radius:12px;padding:13px 19px;color:#fff;background:linear-gradient(110deg,#e83e51,#ff7277);font:800 12px var(--sans);box-shadow:0 8px 22px #ed405233;cursor:pointer;transition:.2s;display:inline-flex;align-items:center;gap:9px}.primary:hover{transform:translateY(-2px);box-shadow:0 12px 28px #ed40524a}.primary:disabled{opacity:.48;cursor:not-allowed;transform:none}.helper{font-size:10px;color:#8c8288;line-height:1.5}.assetrow{margin-top:12px;display:flex;align-items:center;gap:9px;font-size:10px;color:#837980}.assetrow label{font-weight:700;color:#b44a54;cursor:pointer}.assetrow input{display:none}.assetname{color:#81777e}
.queuehead{display:flex;justify-content:space-between;align-items:center;margin:18px 0 9px}.queuelabel{font-size:10px;font-weight:800;letter-spacing:.12em;color:#8c7f85}.count{font-size:10px;font-weight:800;color:var(--red);background:#fff0ef;border:1px solid #ffd8d6;border-radius:30px;padding:5px 9px}.queue{display:grid;gap:7px}.empty{border:1px solid #f6e8e6;border-radius:12px;padding:13px;text-align:center;color:#a59ba0;font-size:10px;background:#fffdfc}.fileitem{display:grid;grid-template-columns:34px minmax(0,1fr) auto;gap:10px;align-items:center;border:1px solid #f4e5e3;background:#fffdfc;border-radius:12px;padding:9px 11px;animation:enter .25s both}.fileicon{width:32px;height:32px;display:grid;place-items:center;border-radius:9px;background:#fff0ef;color:var(--red);font-size:9px;font-weight:900}.filename{font-size:11px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.filesize{font-size:9px;color:#a59ba0;margin-top:3px}.filestatus{font-size:9px;color:#a49aa0;font-weight:800}.filestatus.done{color:var(--green)}.filestatus.error{color:var(--red)}
.statuspanel{margin-top:15px;border:1px solid #f3d7d5;border-radius:16px;background:linear-gradient(135deg,#fff9f8,#fff);padding:14px 15px;display:none;animation:enter .3s both}.statuspanel.show{display:block}.statusrow{display:flex;justify-content:space-between;align-items:center;gap:10px}.statusname{font-size:11px;font-weight:800}.percent{font:700 17px var(--display);color:var(--red)}.bartrack{height:9px;background:#f8e5e3;border-radius:30px;overflow:hidden;margin:10px 0 8px}.barfill{height:100%;width:0;border-radius:30px;background:linear-gradient(90deg,#ed4052,#ff9b91);box-shadow:0 0 12px #ed405244;transition:width .35s ease;position:relative}.barfill:after{content:"";position:absolute;inset:0;background:linear-gradient(90deg,transparent,#ffffff88,transparent);transform:translateX(-100%);animation:shimmerbar 1.6s infinite}.statusdetail{display:flex;justify-content:space-between;gap:10px;font-size:9px;font-weight:800;color:#9c8f95;letter-spacing:.06em}.currentfile{font-size:10px;color:#7e7379;margin-top:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.errorline{font-size:10px;color:#c43b4a;margin-top:8px;line-height:1.5}.resultbox{display:none;margin-top:13px;border-top:1px solid #f3e3e1;padding-top:13px}.resultbox.show{display:block}.resulthead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.resulttitle{font:700 12px var(--display)}.resultactions{display:flex;gap:8px;flex-wrap:wrap}.resultlink{border:0;border-radius:10px;padding:10px 13px;text-decoration:none;font-size:10px;font-weight:800;display:inline-flex;align-items:center;justify-content:center;gap:7px;transition:.2s}.downloadall{background:var(--red);color:#fff;box-shadow:0 6px 16px #ed405229}.downloadall:hover{background:#d92f43;transform:translateY(-1px)}.preview{background:#fff0ef;color:#d83e4d;border:1px solid #ffd4d2}.preview:hover{background:#ffe4e2}.pdfresults{display:grid;gap:7px}.pdfrow{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 10px;background:#fff;border:1px solid #f4e7e5;border-radius:10px}.pdfname{font-size:10px;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pdfbuttons{display:flex;gap:6px;flex-shrink:0}.pdfbuttons .resultlink{padding:7px 10px;font-size:9px}.foot{display:flex;justify-content:space-between;gap:12px;margin-top:13px;color:#a69ba0;font-size:9px;font-weight:700;letter-spacing:.06em}.toast{position:fixed;left:50%;bottom:22px;transform:translate(-50%,20px);opacity:0;pointer-events:none;background:#2e292d;color:#fff;padding:11px 16px;border-radius:30px;font-size:11px;font-weight:700;box-shadow:0 10px 30px #3d202022;transition:.25s;z-index:10}.toast.show{opacity:1;transform:translate(-50%,0)}
@media(max-width:720px){.shell{width:min(100% - 24px,600px);padding-top:14px}.topbar{margin-bottom:17px}.hero{grid-template-columns:1fr;margin-bottom:15px}.hero-art{display:none}h1{font-size:42px;margin:11px 0}.sub{font-size:12px}.workhead{padding:14px 16px}.workbody{padding:14px 15px}.step{display:none}.dropzone{min-height:150px}.actionrow{align-items:flex-start;flex-direction:column}.primary{width:100%;justify-content:center}.helper{padding:0 3px}.foot{font-size:8px}.resulthead{align-items:flex-start;flex-direction:column}.pdfrow{align-items:flex-start;flex-direction:column}.pdfbuttons{width:100%}.pdfbuttons .resultlink{flex:1}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation-duration:.01ms!important;animation-iteration-count:1!important;scroll-behavior:auto!important;transition-duration:.01ms!important}}
</style>
</head><body><div class="shell">
<nav class="topbar"><div class="brand"><div class="brandmark">✦</div><div>CVFLOW <small>PDF STUDIO</small></div></div><div class="local"><span class="dot"></span> Private · Temporary cloud processing</div></nav>
<section class="hero"><div><div class="eyebrow">Your CV, beautifully preserved</div><h1>Make your HTML CV<br><span>PDF-perfect.</span></h1><p class="sub">Turn one CV or an entire folder of HTML resumes into crisp, continuous single-page PDFs. Add your files and conversion starts automatically — no extra steps.</p></div><div class="hero-art"><div class="sheet"></div><div class="spark a">✳</div><div class="spark b">✦</div></div></section>
<section class="workspace"><div class="workhead"><div class="worktitle">Your conversion workspace</div><div class="step">01 UPLOAD · 02 CONVERT · 03 PREVIEW & DOWNLOAD</div></div><div class="workbody">
<div class="dropzone" id="dropzone" role="button" tabindex="0" aria-label="Upload HTML CV files"><div class="uploadicon">↑</div><div class="dropmain">Drop your HTML CVs here or <em>choose files</em></div><div class="dropsub">Select multiple files — conversion begins as soon as they are added.</div><div class="dropmeta">HTML · HTM / UP TO 30 FILES · 150 MB TOTAL</div></div><input id="htmlfiles" type="file" accept=".html,.htm,text/html" multiple>
<div class="actionrow"><button class="primary" id="uploadBtn" type="button">＋ Upload your HTML(s) <span>→</span></button><div class="helper">Automatic conversion · Continuous single-page PDF · No A4 splitting</div></div>
<div class="assetrow"><span>Need local images, fonts or CSS? Add the ZIP before selecting HTML:</span><label for="assets">Choose supporting ZIP</label><span class="assetname" id="assetname">Optional</span><input id="assets" type="file" accept=".zip,application/zip"></div>
<div class="queuehead"><div class="queuelabel">FILES IN THIS BATCH</div><div class="count" id="count">0 / 30</div></div><div class="queue" id="queue"><div class="empty">Your selected HTML files will appear here.</div></div>
<section class="statuspanel" id="statuspanel" aria-live="polite"><div class="statusrow"><div class="statusname" id="statusname">Preparing your PDFs</div><div class="percent" id="percent">0%</div></div><div class="bartrack"><div class="barfill" id="barfill"></div></div><div class="statusdetail"><span id="statusdetail">UPLOADING FILES</span><span id="filecounter">0 / 0 COMPLETE</span></div><div class="currentfile" id="currentfile">Your files are being prepared…</div><div class="resultbox" id="resultbox"></div><div class="errorline" id="errorline"></div></section>
<div class="foot"><span>✦ TEMPORARY CLOUD PROCESSING · AUTO-CLEANUP</span><span>CHROME / EDGE RENDER ENGINE</span></div></div></section></div><div class="toast" id="toast"></div>
<script>
(()=>{const $=id=>document.getElementById(id),input=$('htmlfiles'),drop=$('dropzone'),queue=$('queue');let files=[],activeJob=null,pollTimer=null,busy=false,toastTimer=null;
const fmtSize=n=>n<1048576?(n/1024).toFixed(0)+' KB':(n/1048576).toFixed(2)+' MB';function toast(msg){const t=$('toast');t.textContent=msg;t.classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),2600)}function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function renderQueue(items){files=items;queue.innerHTML='';$('count').textContent=files.length+' / 30';if(!files.length){queue.innerHTML='<div class="empty">Your selected HTML files will appear here.</div>';return}files.forEach(f=>{const el=document.createElement('div');el.className='fileitem';el.innerHTML=`<div class="fileicon">CV</div><div style="min-width:0"><div class="filename" title="${esc(f.name)}">${esc(f.name)}</div><div class="filesize">${fmtSize(f.size)}</div></div><div class="filestatus">READY</div>`;queue.appendChild(el)})}
function setBusy(v){busy=v;$('uploadBtn').disabled=v;$('uploadBtn').innerHTML=v?'◌ Converting your CVs…':'＋ Upload your HTML(s) <span>→</span>';drop.style.pointerEvents=v?'none':'auto';drop.style.opacity=v?'.6':'1'}
function renderResults(data){const box=$('resultbox');box.innerHTML='';box.classList.add('show');const good=(data.files||[]).filter(f=>f.status==='completed'&&f.download);if(!good.length){box.textContent='No PDFs were created. Review the error message above and try again.';return}const head=document.createElement('div');head.className='resulthead';head.innerHTML='<div class="resulttitle">Your PDFs are ready to view or save</div><div class="resultactions"></div>';const acts=head.querySelector('.resultactions');if(data.download_all){const a=document.createElement('a');a.className='resultlink downloadall';a.href=data.download_all;a.textContent='↓ Download all PDFs (ZIP)';acts.appendChild(a)}box.appendChild(head);const list=document.createElement('div');list.className='pdfresults';good.forEach(f=>{const row=document.createElement('div');row.className='pdfrow';const name=document.createElement('div');name.className='pdfname';name.textContent=f.pdf_name||f.name;const buttons=document.createElement('div');buttons.className='pdfbuttons';const p=document.createElement('a');p.className='resultlink preview';p.href=f.preview||f.download.replace('/download/','/preview/');p.target='_blank';p.rel='noopener';p.textContent='↗ Preview PDF';const d=document.createElement('a');d.className='resultlink downloadall';d.href=f.download;d.textContent='↓ Download PDF';buttons.append(p,d);row.append(name,buttons);list.appendChild(row)});box.appendChild(list);box.scrollIntoView({behavior:'smooth',block:'nearest'});toast(good.length+' PDF'+(good.length===1?' is':'s are')+' ready')}
function setProgress(data){$('statuspanel').classList.add('show');const terminal=data.status==='completed'||data.status==='failed';$('statusname').textContent=data.status==='completed'?'Your PDFs are ready!':data.status==='failed'?'Conversion needs attention':data.status==='running'?'Creating your PDFs…':'Preparing your files…';const pct=Math.max(0,Math.min(100,Number(data.progress)||0));$('percent').textContent=Math.round(pct)+'%';$('barfill').style.width=pct+'%';$('statusdetail').textContent=(data.phase||'PROCESSING').toUpperCase();$('filecounter').textContent=(data.completed||0)+' / '+(data.total||0)+' FILES COMPLETE';$('currentfile').textContent=data.current_file?'Now converting: '+data.current_file:(terminal?'All available documents have finished processing.':'Waiting for the render engine…');$('errorline').textContent=(data.errors||[]).map(x=>x.name+': '+x.error).join(' · ');if(data.files)data.files.forEach((f,i)=>{const row=queue.children[i],s=row&&row.querySelector('.filestatus');if(s){s.textContent=f.status.toUpperCase();s.className='filestatus '+(f.status==='completed'?'done':f.status==='failed'?'error':'')}});if(terminal){renderResults(data);setBusy(false)}}
async function poll(){if(!activeJob)return;try{const r=await fetch('/api/jobs/'+activeJob,{cache:'no-store'});if(!r.ok)throw Error('Unable to read conversion status');const d=await r.json();setProgress(d);if(d.status==='completed'||d.status==='failed'){clearInterval(pollTimer);pollTimer=null}}catch(e){$('errorline').textContent=e.message;clearInterval(pollTimer);pollTimer=null;setBusy(false)}}
async function startConversion(selected){if(busy||!selected.length)return;setBusy(true);$('resultbox').classList.remove('show');$('resultbox').innerHTML='';$('errorline').textContent='';$('statuspanel').classList.add('show');setProgress({status:'queued',progress:0,total:selected.length,completed:0,phase:'UPLOADING FILES'});const fd=new FormData();selected.forEach(f=>fd.append('htmlfiles',f,f.name));const asset=$('assets').files[0];if(asset)fd.append('assets',asset,asset.name);try{const res=await fetch('/api/convert',{method:'POST',body:fd});const data=await res.json();if(!res.ok)throw Error(data.error||'Could not start conversion');activeJob=data.job_id;pollTimer=setInterval(()=>poll(),900);await poll()}catch(e){setBusy(false);$('statusname').textContent='Upload failed';$('errorline').textContent=e.message;$('percent').textContent='0%';toast(e.message)}}
function acceptFiles(list){if(busy)return;const incoming=Array.from(list||[]),valid=incoming.filter(f=>/\.html?$/i.test(f.name));if(valid.length!==incoming.length)toast('Only .html and .htm files are supported');if(!valid.length)return;if(valid.length>30){toast('Please select no more than 30 HTML files');return}files=valid;renderQueue(files);startConversion(files)}
$('uploadBtn').addEventListener('click',()=>input.click());drop.addEventListener('click',()=>input.click());drop.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();input.click()}});input.addEventListener('change',e=>{acceptFiles(e.target.files);input.value=''});['dragenter','dragover'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('drag')}));['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('drag')}));drop.addEventListener('drop',e=>acceptFiles(e.dataTransfer.files));$('assets').addEventListener('change',e=>$('assetname').textContent=e.target.files[0]?.name||'Optional');renderQueue([])})();
</script></body></html>'''

PRINT_OVERRIDE = """
@media print {
  html, body { width:1200px !important; height:auto !important; min-height:0 !important; margin:0 !important; overflow:visible !important; background:#f0ebe5 !important; }
  body { padding:2rem 1.5rem !important; -webkit-print-color-adjust:exact !important; print-color-adjust:exact !important; }
  .resume { max-width:1100px !important; margin:0 auto !important; background:#fff !important; box-shadow:0 20px 40px -14px rgba(0,0,0,.12) !important; border-radius:16px !important; overflow:hidden !important; padding:2rem 2.5rem 2.5rem !important; }
  .print-btn { display:none !important; }
  * { -webkit-print-color-adjust:exact !important; print-color-adjust:exact !important; }
  .section,.job { break-inside:auto !important; page-break-inside:auto !important; }
}
"""


def safe_extract_zip(zip_path: Path, destination: Path):
    total = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                continue
            parts = Path(name).parts
            if any(part in ("..", "") for part in parts):
                continue
            if info.is_dir():
                continue
            total += info.file_size
            if total > 100 * 1024 * 1024:
                raise ValueError("The assets ZIP expands to more than 100 MB.")
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def _update_job(job_id: str, **values):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(values)


def _job_snapshot(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return None
        return {**job, "files": [dict(item) for item in job["files"]], "errors": list(job["errors"])}


def _convert_one(page, source_url: str, pdf_path: Path):
    page.goto(source_url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.evaluate("document.fonts.ready")
        page.wait_for_load_state("networkidle", timeout=12000)
    except PlaywrightTimeoutError:
        pass
    page.wait_for_timeout(700)
    page.add_style_tag(content=PRINT_OVERRIDE)
    page.emulate_media(media="print")
    page.wait_for_timeout(180)
    metrics = page.evaluate("""() => {
      const body=document.body, root=document.documentElement, width=1200;
      const bottoms=Array.from(body.children).map(el=>el.getBoundingClientRect().bottom);
      const height=Math.ceil(Math.max(body.scrollHeight,root.scrollHeight,body.getBoundingClientRect().height,...bottoms));
      return {width,height,title:document.title||'HTML document'};
    }""")
    width_px = 1200
    height_px = max(300, int(metrics["height"]) + 2)
    if height_px > MAX_PDF_HEIGHT:
        raise ValueError(f"Document height ({height_px}px) exceeds the {MAX_PDF_HEIGHT}px single-page safety limit. Reduce content or font size.")
    page.add_style_tag(content=f"""
      @page {{ size:{width_px}px {height_px}px !important; margin:0 !important; }}
      @media print {{ html,body {{ width:{width_px}px !important; height:auto !important; }} }}
    """)
    page.pdf(path=str(pdf_path), width=f"{width_px}px", height=f"{height_px}px", print_background=True,
             margin={"top":"0px","right":"0px","bottom":"0px","left":"0px"},
             prefer_css_page_size=False, scale=1)


def _run_batch(job_id: str):
    job_dir = WORK_DIR / job_id
    files = _job_snapshot(job_id)["files"]
    total = len(files)
    completed = 0
    errors = []
    browser = None
    try:
        _update_job(job_id, status="running", phase="STARTING RENDER ENGINE", progress=1)
        with sync_playwright() as p:
            # Chromium is installed in the deployment Docker image.
            browser = p.chromium.launch(headless=True,
                                        args=["--no-sandbox", "--disable-dev-shm-usage"])
            context = browser.new_context(viewport={"width":1200,"height":1000}, device_scale_factor=1,
                                          ignore_https_errors=True)
            for index, item in enumerate(files):
                source_path = job_dir / item["stored_name"]
                pdf_name = f"{Path(item['name']).stem}-continuous.pdf"
                pdf_path = job_dir / "output" / f"{index:03d}-{secure_filename(pdf_name)}"
                pdf_path.parent.mkdir(parents=True, exist_ok=True)
                _update_job(job_id, current_file=item["name"], phase=f"RENDERING {index+1} OF {total}",
                            progress=round((completed / total) * 94) + 2)
                _update_file(job_id, index, status="rendering")
                page = context.new_page()
                try:
                    source_url = f"http://127.0.0.1:{os.environ.get('PORT', '10000')}/job/{job_id}/{quote(item['stored_name'])}"
                    _convert_one(page, source_url, pdf_path)
                    item_update = {"status":"completed", "download":f"/api/jobs/{job_id}/download/{index}",
                                   "preview":f"/api/jobs/{job_id}/preview/{index}", "pdf_name":pdf_name}
                    _update_file(job_id, index, **item_update)
                except Exception as exc:
                    error = str(exc)
                    errors.append({"name":item["name"],"error":error})
                    _update_file(job_id, index, status="failed", error=error)
                finally:
                    page.close()
                completed += 1
                _update_job(job_id, completed=completed, errors=list(errors),
                            progress=round((completed / total) * 94) + 5,
                            phase=f"PROCESSED {completed} OF {total}")
            context.close()
            browser.close()
            browser = None
        # Create a ZIP containing only successful PDFs.
        output_zip = job_dir / "converted-pdfs.zip"
        with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            snap = _job_snapshot(job_id)
            for item in snap["files"]:
                if item["status"] == "completed":
                    index = snap["files"].index(item)
                    pdf_path = job_dir / "output" / f"{index:03d}-{secure_filename(item['pdf_name'])}"
                    if pdf_path.is_file():
                        zf.write(pdf_path, arcname=item["pdf_name"])
        final_status = "completed" if not errors else ("failed" if completed == 0 else "completed")
        _update_job(job_id, status=final_status, phase="EXPORT READY", progress=100,
                    current_file="", completed=completed, errors=list(errors),
                    download_all=f"/api/jobs/{job_id}/download-all" if any(x["status"] == "completed" for x in _job_snapshot(job_id)["files"]) else None)
    except Exception as exc:
        _update_job(job_id, status="failed", phase="ENGINE ERROR", progress=100,
                    current_file="", errors=errors + [{"name":"Batch","error":str(exc)}])
    finally:
        if browser:
            try: browser.close()
            except Exception: pass
        def cleanup():
            time.sleep(30 * 60)
            shutil.rmtree(job_dir, ignore_errors=True)
            with JOBS_LOCK:
                JOBS.pop(job_id, None)
        threading.Thread(target=cleanup, daemon=True).start()


def _update_file(job_id: str, index: int, **values):
    with JOBS_LOCK:
        if job_id in JOBS and 0 <= index < len(JOBS[job_id]["files"]):
            JOBS[job_id]["files"][index].update(values)


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/")
def home():
    return render_template_string(PAGE)


@app.get("/job/<job_id>/<path:filename>")
def job_file(job_id, filename):
    root = (WORK_DIR / job_id).resolve()
    if not root.exists() or not (WORK_DIR / job_id).is_dir():
        abort(404)
    return send_from_directory(root, filename)


@app.post("/api/convert")
def start_conversion():
    uploads = request.files.getlist("htmlfiles")
    uploads = [f for f in uploads if f and f.filename]
    if not uploads:
        return jsonify(error="Choose at least one HTML file."), 400
    if len(uploads) > MAX_FILES_PER_BATCH:
        return jsonify(error=f"A batch can contain up to {MAX_FILES_PER_BATCH} HTML files."), 400
    invalid = [f.filename for f in uploads if not f.filename.lower().endswith((".html", ".htm"))]
    if invalid:
        return jsonify(error="Only .html and .htm files are supported: " + ", ".join(invalid[:5])), 400

    job_id = uuid.uuid4().hex
    job_dir = WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    records = []
    try:
        for index, upload in enumerate(uploads):
            original = secure_filename(upload.filename) or f"document-{index+1}.html"
            stored = f"source-{index+1:03d}-{original}"
            upload.save(job_dir / stored)
            records.append({"name":upload.filename, "stored_name":stored, "status":"queued"})
        assets = request.files.get("assets")
        if assets and assets.filename:
            if not assets.filename.lower().endswith(".zip"):
                raise ValueError("Supporting assets must be uploaded as a ZIP file.")
            zip_path = job_dir / "assets-upload.zip"
            assets.save(zip_path)
            safe_extract_zip(zip_path, job_dir)
            zip_path.unlink(missing_ok=True)
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify(error=str(exc)), 400

    with JOBS_LOCK:
        JOBS[job_id] = {"job_id":job_id, "status":"queued", "phase":"QUEUED FOR RENDERING",
                        "progress":0, "completed":0, "total":len(records), "current_file":"",
                        "files":records, "errors":[], "download_all":None,
                        "created_at":datetime.now(timezone.utc).isoformat()}
    threading.Thread(target=_run_batch, args=(job_id,), daemon=True).start()
    return jsonify(job_id=job_id), 202


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    data = _job_snapshot(job_id)
    if not data:
        return jsonify(error="Job not found or expired."), 404
    return jsonify(data)


@app.get("/api/jobs/<job_id>/download/<int:index>")
def download_one(job_id, index):
    data = _job_snapshot(job_id)
    if not data or index < 0 or index >= len(data["files"]):
        abort(404)
    item = data["files"][index]
    if item.get("status") != "completed":
        abort(404)
    path = WORK_DIR / job_id / "output" / f"{index:03d}-{secure_filename(item['pdf_name'])}"
    if not path.is_file():
        abort(404)
    return send_file(path, as_attachment=True, download_name=item["pdf_name"], mimetype="application/pdf")


@app.get("/api/jobs/<job_id>/preview/<int:index>")
def preview_one(job_id, index):
    data = _job_snapshot(job_id)
    if not data or index < 0 or index >= len(data["files"]):
        abort(404)
    item = data["files"][index]
    if item.get("status") != "completed":
        abort(404)
    path = WORK_DIR / job_id / "output" / f"{index:03d}-{secure_filename(item['pdf_name'])}"
    if not path.is_file():
        abort(404)
    response = send_file(path, as_attachment=False, download_name=item["pdf_name"], mimetype="application/pdf")
    response.headers["Content-Disposition"] = f'inline; filename="{secure_filename(item["pdf_name"])}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/jobs/<job_id>/download-all")
def download_all(job_id):
    data = _job_snapshot(job_id)
    if not data:
        abort(404)
    path = WORK_DIR / job_id / "converted-pdfs.zip"
    if not path.is_file():
        abort(404)
    return send_file(path, as_attachment=True, download_name="converted-pdfs.zip", mimetype="application/zip")


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="Upload exceeds the 150 MB request limit."), 413


@app.get("/health")
def health():
    return jsonify(status="ok")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
