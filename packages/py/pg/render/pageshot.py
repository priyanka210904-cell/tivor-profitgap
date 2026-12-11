"""The client dashboard page drawn in headless Chromium, with no network (04 §15 O5 and O7; 06 §13.3 UI-01, UI-02,
UI-04; the screenshots of step 12b's tester and step 13's visual tester).

    drawn = draw(files, out_dir)        # files: {"data.json": bytes, "provenance.json": bytes, "spec.json": bytes}

How: a local HTTP server on 127.0.0.1 (a free port, this process only) serves the built dashboard bundle and the job's
three page files at the paths the page reads after sign-in (`/j/<code>`, `/v1/dashboards/<code>[/<file>]`). Nothing
else is answered: any other request is a failed load. For every width (1440 desktop, 390 phone) and theme (light,
dark) Chromium runs twice: once with `--dump-dom`, reading the page's own self-test (`#tivor-self-test`) and a probe
(`#tivor-probe`), once with `--screenshot` at the page's full height. The probe is added only to the copy of the page
this harness serves, never to the published bundle: before the page's code runs it records console errors and failed
loads; after the self-test it measures sideways scroll, counts the drawn charts and tries each period of the year
switch. Colour pixels (chroma = max(R,G,B) - min(R,G,B) > 2, 06 §0.1) are counted on every screenshot with Pillow.

Which Chromium: `PG_CHROMIUM` (a path), else `chromium`, `chromium-browser`, `google-chrome` on the PATH. The server
image has Debian's Chromium (Dockerfile.server). Which bundle: `DASHBOARD_BUNDLE_DIR`, else `apps/dashboard/dist`; it
must be a built bundle (an `index.html` that loads `/assets/`), never the sources. With either missing, `draw` returns
`not_run` with the reason and draws nothing: a check that could not run is never a pass.

Synthetic data only in tests (CLAUDE.md S6). Each run uses a fresh Chromium profile in a temporary folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
WIDTHS = (1440, 390)
THEMES = ("light", "dark")
CODE = "J-PAGESHOT"                                # the job code in the served address (no client data)
FILES = ("data.json", "provenance.json", "spec.json")
CHROMA = 2                                         # 06 §0.1: a pixel with chroma above this is a colour pixel
TIMEOUT_S = 60                                     # per Chromium run; PG_CHROMIUM_TIMEOUT_S overrides it (CI: 120)
MAX_HEIGHT = 16000                                 # a screenshot taller than this is cut, and that is said
BUDGET_MS = "8000"
EXTRA_VIEWS = ("expanded", "drawer")               # AT-7.5's other views (plan 2026-11-27 gap 3.8)
VIEW_WORDS = {"expanded": "every module expanded", "drawer": "a figure's drawer open"}                                 # Chromium's virtual time for the page and the probe

PROBE = r"""<script>(function(){
var P={errors:[],failed:[],periods:[],done:false};window.__tivorProbe=P;
var oe=console.error;console.error=function(){try{P.errors.push(Array.prototype.map.call(arguments,String).join(' ').slice(0,300));}catch(e){}return oe.apply(console,arguments);};
window.addEventListener('error',function(e){var t=e.target;if(t&&t!==window&&(t.src||t.href)){P.failed.push(String(t.src||t.href));}else{P.errors.push(String(e.message||e).slice(0,300));}},true);
window.addEventListener('unhandledrejection',function(e){P.errors.push(('unhandled: '+String(e.reason)).slice(0,300));});
function write(){var st=document.getElementById('tivor-self-test');if(window.parent!==window){window.parent.postMessage({tivorProbe:JSON.stringify(P),tivorSelfTest:st?st.textContent:null,tivorPage:document.body?document.body.innerHTML:''},'*');}}
function measure(){var d=document.documentElement;P.scroll_width=d.scrollWidth;P.inner_width=window.innerWidth;P.height=Math.max(d.scrollHeight,document.body?document.body.scrollHeight:0);
P.too_wide=[];if(d.scrollWidth>window.innerWidth){var all=document.body.querySelectorAll('*');for(var j=0;j<all.length&&P.too_wide.length<5;j++){var r=all[j].getBoundingClientRect();
if(r.right>window.innerWidth+1&&r.width>0){var c=all[j].children,inner=false;for(var k=0;k<c.length;k++){if(c[k].getBoundingClientRect().right>window.innerWidth+1){inner=true;break;}}
if(!inner)P.too_wide.push(all[j].tagName.toLowerCase()+(all[j].className&&typeof all[j].className==='string'?'.'+all[j].className.split(' ').join('.'):'')+' '+Math.round(r.right));}}}
var charts=document.querySelectorAll('.pgd-chart');P.charts=charts.length;P.empty_charts=0;for(var i=0;i<charts.length;i++){var s=charts[i].querySelector('svg');if(!s||!s.querySelector('*'))P.empty_charts++;}
function box(sel){var e=document.querySelector(sel);if(!e)return null;var r=e.getBoundingClientRect();return [Math.round(r.left+window.scrollX),Math.round(r.top+window.scrollY),Math.round(r.width),Math.round(r.height)];}
P.rects={hero:box('.pgd-mod--hero')};}
function periods(){var bs=Array.prototype.slice.call(document.querySelectorAll('[data-period]'));var ids=bs.map(function(b){return b.getAttribute('data-period');});var first=(document.querySelector('[data-period-shown]')||{}).getAttribute?document.querySelector('[data-period-shown]').getAttribute('data-period-shown'):null;
ids.concat(first?[first]:[]).forEach(function(id){var b=Array.prototype.slice.call(document.querySelectorAll('[data-period]')).filter(function(x){return x.getAttribute('data-period')===id;})[0];var before=P.errors.length;if(b){b.click();}var shown=document.querySelector('[data-period-shown]');var st=null;try{if(window.PG&&window.PG.checkView){var r=window.PG.checkView();st={passed:!!r.passed,rules:(r.failures||[]).map(function(f){return String(f.rule);})};}}catch(e){P.errors.push('probe: '+String(e));}P.periods.push({id:id,shown:shown?shown.getAttribute('data-period-shown'):null,errors:P.errors.length-before,self_test:st});});}
function proofs(){P.proofs=[];var items=Array.prototype.slice.call(document.querySelectorAll('.pgd-action .pgd-proof__list [data-prov]'));items.forEach(function(b){var before=P.errors.length;b.click();var d=document.querySelector('.pgd-modal--drawer');var o={prov:b.getAttribute('data-prov'),kind:b.getAttribute('data-figure'),open:!!d,errors:0,places:[],definition:null,check:null};if(d){var hs=d.querySelectorAll('.pgd-h3');for(var i=0;i<hs.length;i++){var n=hs[i].nextElementSibling;if(!n)continue;if(n.tagName==='UL'){o.places=Array.prototype.map.call(n.querySelectorAll('li'),function(x){return x.textContent;});}else if(o.definition===null){o.definition=n.textContent;}else{o.check=n.textContent;}}var c=d.querySelector('button[data-close]');if(c)c.click();}o.errors=P.errors.length-before;P.proofs.push(o);});}
function view(){var m=location.search.match(/[?&]view=([a-z]+)/);var v=m?m[1]:'open';P.view={name:v,found:0,applied:0};if(v==='expanded'){var bs=Array.prototype.slice.call(document.querySelectorAll('button[aria-expanded="false"]'));P.view.found=bs.length;bs.forEach(function(b){b.click();if(b.getAttribute('aria-expanded')==='true')P.view.applied++;});}else if(v==='drawer'){var f=document.querySelector('.pgd-figbtn[data-figure="1"]');P.view.found=f?1:0;if(f){f.click();var dw=document.querySelector('.pgd-modal--drawer');if(dw){P.view.applied=1;P.view.entry=dw.querySelectorAll('.pgd-h3').length>0;}}}}
function ready(){var n=document.getElementById('tivor-self-test');return !!(n&&n.textContent&&n.textContent.trim());}
var tries=0;var t=setInterval(function(){tries++;if(ready()||tries>150){clearInterval(t);try{measure();P.self_test_found=ready();periods();proofs();view();measure();}catch(e){P.errors.push('probe: '+String(e));}P.done=true;write();}},20);
})();</script>"""


FRAME = """<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;background:#fff}
iframe{display:block;border:0}</style></head><body><iframe id="f" src="/j/%(code)s%(q)s" width="%(w)s" height="%(h)s"
title="page"></iframe><script>window.addEventListener('message',function(e){if(!e.data||!e.data.tivorProbe)return;
function put(id,t){var n=document.getElementById(id);if(n)n.remove();n=document.createElement('script');
n.type='application/json';n.id=id;n.textContent=t;document.body.appendChild(n);}put('tivor-probe',e.data.tivorProbe);
if(e.data.tivorSelfTest)put('tivor-self-test',e.data.tivorSelfTest);
if(typeof e.data.tivorPage==='string')put('tivor-page',JSON.stringify(e.data.tivorPage).replace(/</g,String.fromCharCode(92)+'u003c'));});</script></body></html>"""


@dataclass
class Drawn:
    not_run: str | None = None                                        # why nothing was drawn (then all else empty)
    shots: dict[tuple[int, str], Path] = field(default_factory=dict)  # (width, theme) -> full-page PNG
    probe: dict[tuple[int, str], dict] = field(default_factory=dict)
    self_test: dict[tuple[int, str], dict | None] = field(default_factory=dict)
    colour_pixels: dict[tuple[int, str], int] = field(default_factory=dict)
    failed_loads: list[str] = field(default_factory=list)              # requests the server could not answer
    cut: list[tuple[int, str]] = field(default_factory=list)           # screenshots cut at MAX_HEIGHT
    page_html: dict[tuple[int, str], str] = field(default_factory=dict)  # the drawn page's body (R-096 on the page)
    # AT-7.5's other views (plan 2026-11-27 gap 3.8), keyed (width, theme, view): {probe, self_test, shot, colour}
    views: dict[tuple[int, str, str], dict] = field(default_factory=dict)
    views_asked: list[tuple[int, str, str]] = field(default_factory=list)


def chromium() -> str | None:
    env = os.environ.get("PG_CHROMIUM")
    if env:
        return env if Path(env).exists() else None
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def bundle_dir() -> Path | None:
    """A built bundle: index.html that loads /assets/ (never the shell's sources, which need Vite)."""
    env = os.environ.get("DASHBOARD_BUNDLE_DIR")
    d = Path(env) if env else REPO / "apps" / "dashboard" / "dist"
    index = d / "index.html"
    if not index.is_file():
        return None
    return d if "/assets/" in index.read_text(encoding="utf-8", errors="replace") else None


def why_not() -> str | None:
    if chromium() is None:
        return "no headless browser here (Chromium is in the server image; PG_CHROMIUM names one)"
    if bundle_dir() is None:
        return "no built dashboard bundle here (DASHBOARD_BUNDLE_DIR or apps/dashboard/dist, made by vite build)"
    return None


def _manifest(files: dict[str, bytes]) -> bytes:
    import hashlib
    data = json.loads(files["data.json"])
    return json.dumps({"job_code": CODE, "efm_sha256": data.get("efm_sha256"), "current": True,
                       "files": {n: {"sha256": hashlib.sha256(files[n]).hexdigest()} for n in FILES if n in files}}
                      ).encode()


class _Server:
    """127.0.0.1 only, one job's files, the built bundle; every unanswered request is recorded."""

    def __init__(self, bundle: Path, files: dict[str, bytes]):
        index = (bundle / "index.html").read_text(encoding="utf-8")
        page = re.sub(r"<head>", "<head>" + PROBE, index, count=1).encode("utf-8")
        routes = {f"/v1/dashboards/{CODE}": ("application/json", _manifest(files))}
        routes.update({f"/v1/dashboards/{CODE}/{n}": ("application/json", files[n]) for n in FILES if n in files})
        failed: list[str] = []
        root = bundle.resolve()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):                                          # noqa: N802 (http.server's name)
                path = self.path.split("?", 1)[0]
                body = ctype = None
                if path == f"/j/{CODE}" or path.startswith(f"/j/{CODE}/"):
                    body, ctype = page, "text/html; charset=utf-8"
                elif path == "/frame":
                    q = dict(p.split("=", 1) for p in self.path.split("?", 1)[-1].split("&") if "=" in p)
                    w, h = (str(int(q.get(k, d))) for k, d in (("w", "1440"), ("h", "900")))
                    v = f"?view={q['v']}" if q.get("v") in EXTRA_VIEWS else ""
                    body, ctype = (FRAME % {"code": CODE, "w": w, "h": h, "q": v}).encode(), "text/html; charset=utf-8"
                elif path in routes:
                    ctype, body = routes[path]
                elif path.startswith("/assets/"):
                    f = (root / path.lstrip("/")).resolve()
                    if f.is_file() and root in f.parents:
                        body = f.read_bytes()
                        ctype = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                                 ".woff2": "font/woff2", ".png": "image/png"}.get(f.suffix, "application/octet-stream")
                if body is None:
                    if path != "/favicon.ico":
                        failed.append(path)
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):                              # quiet
                pass

        self.failed = failed
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def _timeout() -> int:
    try:
        return max(10, int(os.environ.get("PG_CHROMIUM_TIMEOUT_S") or TIMEOUT_S))
    except ValueError:
        return TIMEOUT_S


def _run(args: list[str], **kw) -> tuple[str, str | None]:
    """(stdout, why it did not finish): Chromium running over its time is recorded, never raised (a page that hangs
    fails O5: "did not finish drawing")."""
    limit = _timeout()
    try:
        out = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=limit, **kw).stdout
        return out or "", None
    except subprocess.TimeoutExpired:
        return "", f"Chromium ran over {limit} s"


def _chrome(exe: str, profile: str, width: int, height: int, theme: str, *extra: str) -> list[str]:
    args = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--disable-background-networking", "--disable-sync", "--hide-scrollbars",
            "--force-color-profile=srgb", "--disable-lcd-text", "--font-render-hinting=none",
            f"--user-data-dir={profile}", f"--window-size={max(width, 600)},{height}",
            f"--virtual-time-budget={BUDGET_MS}"]
    if theme == "dark":
        args.append("--blink-settings=preferredColorScheme=0")         # prefers-color-scheme: dark
    else:
        args.append("--blink-settings=preferredColorScheme=1")
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        args.append("--no-sandbox")                                    # root in a container (CI's docker run)
    return args + list(extra)


def _node(dom: str, node_id: str) -> dict | None:
    m = re.search(rf'<script[^>]*id="{node_id}"[^>]*>(.*?)</script>', dom, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def _crop(png: Path, width: int) -> None:
    """The window is at least 600 wide (Chromium's smallest window); keep only the frame's own width."""
    from PIL import Image

    with Image.open(png) as im:
        if im.width > width:
            im.crop((0, 0, width, im.height)).save(png)


def colour_pixels(png: Path) -> int:
    """Pixels with chroma (max(R,G,B) - min(R,G,B)) above CHROMA (06 §0.1)."""
    from PIL import Image, ImageChops

    with Image.open(png) as im:
        r, g, b = im.convert("RGB").split()
    hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
    lo = ImageChops.darker(ImageChops.darker(r, g), b)
    return sum(ImageChops.subtract(hi, lo).histogram()[CHROMA + 1:])


def draw(files: dict[str, bytes], out_dir: Path | str, views=None, extra=None) -> Drawn:
    """Draw the page at every (width, theme) of `views` (default: every width and theme; O5 and O7 need them all),
    then each view of `extra` (default with `views` None: EXTRA_VIEWS, AT-7.5) at every (width, theme) drawn."""
    why = why_not()
    if why:
        return Drawn(not_run=why)
    exe, bundle, out = chromium(), bundle_dir(), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    drawn = Drawn()
    wanted = list(views) if views is not None else [(w, t) for w in WIDTHS for t in THEMES]
    others = list(extra) if extra is not None else (list(EXTRA_VIEWS) if views is None else [])
    drawn.views_asked = [(w, t, v) for v in others for w, t in wanted]
    with _Server(bundle, files) as srv, tempfile.TemporaryDirectory(prefix="pg-chrome-") as tmp:
        for width, theme in wanted:
            key = (width, theme)
            profile = str(Path(tmp) / f"p{width}{theme}")
            dom, late = _run(_chrome(exe, profile, width, 900, theme, "--dump-dom",
                                     f"{srv.base}/frame?w={width}&h=900"))
            probe = _node(dom, "tivor-probe") or {"done": False}
            if late:
                probe = dict(probe, done=False, late=late)
            drawn.probe[key] = probe
            drawn.self_test[key] = _node(dom, "tivor-self-test")
            page = _node(dom, "tivor-page")
            if isinstance(page, str):
                drawn.page_html[key] = page
            height = int(probe.get("height") or 900)
            if height > MAX_HEIGHT:
                drawn.cut.append(key)
                height = MAX_HEIGHT
            shot = out / f"dashboard-{width}-{theme}.png"
            _out, late = _run(_chrome(exe, profile + "s", width, max(height, 400), theme, f"--screenshot={shot}",
                                      f"{srv.base}/frame?w={width}&h={max(height, 400)}"))
            if late:
                probe["shot_late"] = late
            if shot.is_file() and not late:
                _crop(shot, width)
                drawn.shots[key] = shot
                drawn.colour_pixels[key] = colour_pixels(shot)
        for width, theme, name in drawn.views_asked:
            drawn.views[(width, theme, name)] = _draw_view(exe, srv, Path(tmp) / f"v{width}{theme}{name}", out,
                                                           width, theme, name)
        drawn.failed_loads = sorted(set(srv.failed))
    return drawn


def _draw_view(exe, srv, profile: Path, out: Path, width: int, theme: str, name: str) -> dict:
    """One of AT-7.5's other views: the page with the view applied by the probe (in both Chromium runs)."""
    q = f"w={width}&v={name}"
    dom, late = _run(_chrome(exe, str(profile), width, 900, theme, "--dump-dom", f"{srv.base}/frame?{q}&h=900"))
    probe = _node(dom, "tivor-probe") or {"done": False}
    if late:
        probe = dict(probe, done=False, late=late)
    v = {"probe": probe, "self_test": _node(dom, "tivor-self-test"), "shot": None, "colour": None}
    height = min(int(probe.get("height") or 900), MAX_HEIGHT)
    shot = out / f"dashboard-{width}-{theme}-{name}.png"
    _out, late = _run(_chrome(exe, str(profile) + "s", width, max(height, 400), theme, f"--screenshot={shot}",
                              f"{srv.base}/frame?{q}&h={max(height, 400)}"))
    if late:
        probe["shot_late"] = late
    if shot.is_file() and not late:
        _crop(shot, width)
        v["shot"], v["colour"] = shot, colour_pixels(shot)
    return v


def views_problems(drawn: Drawn) -> list[str]:
    """AT-7.5 on the other views (plan 2026-11-27 gap 3.8): each asked view drawn and probed, the view applied (every
    "Show the numbers" opened; a figure's drawer open, showing its provenance), the page's self-test passed, no
    console error, no failed load, no sideways scroll, no chart empty, a screenshot with zero colour pixels."""
    if drawn.not_run:
        return []
    fails = []
    for key in drawn.views_asked:
        width, theme, name = key
        where = f"{width} wide, {theme}, {VIEW_WORDS.get(name, name)}"
        v = drawn.views.get(key) or {}
        p = v.get("probe") or {}
        if not p.get("done"):
            fails.append(f"{where}: the page did not finish drawing" + (f" ({p['late']})" if p.get("late") else ""))
            continue
        fails += [f"{where}: console error: {e}" for e in p.get("errors") or []]
        fails += [f"{where}: failed load: {u}" for u in p.get("failed") or []]
        shown = p.get("view") or {}
        if shown.get("name") != name:
            fails.append(f"{where}: the view was not applied")
        elif int(shown.get("applied") or 0) != int(shown.get("found") or 0) or (
                name == "drawer" and not int(shown.get("applied") or 0)):
            fails.append(f"{where}: {shown.get('applied')} of {shown.get('found')} opened")
        elif name == "drawer" and not shown.get("entry"):
            fails.append(f"{where}: the drawer shows nothing of where the number came from")
        if int(p.get("scroll_width") or 0) > int(p.get("inner_width") or 0):
            wide = ", ".join(p.get("too_wide") or [])
            fails.append(f"{where}: sideways scroll ({p.get('scroll_width')} wide in {p.get('inner_width')})"
                         + (f": {wide}" if wide else ""))
        if int(p.get("empty_charts") or 0):
            fails.append(f"{where}: {p['empty_charts']} chart(s) drew nothing")
        st = v.get("self_test")
        if st is None:
            fails.append(f"{where}: the page's self-test did not run")
        elif not st.get("passed"):
            fails.append(f"{where}: the page's self-test failed: "
                         + ", ".join(sorted({str(f.get('rule')) for f in st.get('failures') or []})))
        if v.get("shot") is None:
            fails.append(f"{where}: no screenshot was made" + (f" ({p['shot_late']})" if p.get("shot_late") else ""))
        elif v.get("colour"):
            fails.append(f"{where}: {v['colour']} colour pixel(s)")
    return fails


def tiles(png: Path, height: int = 1800) -> list[bytes]:
    """A full-page screenshot cut top to bottom into PNG parts of at most `height` pixels (one task input each)."""
    import io

    from PIL import Image

    out = []
    with Image.open(png) as im:
        for top in range(0, im.height, height):
            buf = io.BytesIO()
            im.crop((0, top, im.width, min(top + height, im.height))).save(buf, format="PNG")
            out.append(buf.getvalue())
    return out


# --- DTP-35: packs look different (09 §11) ----------------------------------------------------------------------

DTP35_MIN_BITS = 10      # [est] in 09 §11; default (owner can change): of a 64-bit difference hash, fixed before measuring
DTP35_PARTS = (("hero", "the hero card"),)   # 09 §11: the hash is of the hero card; the header motif is checked
#                                                as 13 different patterns and glyphs (test_rehearsal AT-7.5)


def _dhash(im) -> int:
    """A 64-bit difference hash: the part shrunk to 9 x 8 greys, one bit per neighbouring pair (left brighter)."""
    from PIL import Image

    g = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = [g.getpixel((col, row)) for row in range(8) for col in range(9)]
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def card_hashes(shot: Path, rects: dict | None) -> dict[str, int | None]:
    """The hero card's hash, cut from a screenshot at the place the probe measured
    (P.rects, page pixels). A part not found, empty or outside the screenshot is None (never a guessed hash)."""
    from PIL import Image

    out: dict[str, int | None] = {}
    with Image.open(shot) as im:
        for part, _words in DTP35_PARTS:
            r = (rects or {}).get(part)
            x, y, w, h = (int(v) for v in r) if r and len(r) == 4 else (0, 0, 0, 0)
            inside = w > 0 and h > 0 and x >= 0 and y >= 0 and x + w <= im.width and y + h <= im.height
            out[part] = _dhash(im.crop((x, y, x + w, y + h))) if inside else None
    return out


def dtp35_problems(looks: dict[str, dict[str, int | None]], min_bits: int = DTP35_MIN_BITS) -> list[str]:
    """09 §11 DTP-35 over the packs' sample pages: for every pair, the hero card differs by at least `min_bits` of 64
    (perceptual hash). A part not found on a page fails (it is never compared as equal or as different)."""
    fails = [f"{pack}: {words} was not found on the drawn page, so DTP-35 cannot be checked"
             for pack, h in sorted(looks.items()) for part, words in DTP35_PARTS if h.get(part) is None]
    packs = sorted(looks)
    for i, a in enumerate(packs):
        for b in packs[i + 1:]:
            for part, words in DTP35_PARTS:
                ha, hb = looks[a].get(part), looks[b].get(part)
                if ha is None or hb is None:
                    continue
                bits = bin(ha ^ hb).count("1")
                if bits < min_bits:
                    fails.append(f"{a} and {b}: {words} differs by {bits} of 64 bits (at least {min_bits})")
    return fails


def o5_problems(drawn: Drawn) -> list[str]:
    """04 §15 O5 on a drawn page: every width and theme drawn and probed, charts populate, zero console errors, zero
    failed loads, zero colour pixels, no sideways scroll, each period of the year switch shows that period; and the
    other views AT-7.5 asks for (every module expanded, a figure's drawer open: views_problems)."""
    if drawn.not_run:
        return []
    fails = [f"failed load: {p}" for p in drawn.failed_loads]
    for width in WIDTHS:
        for theme in THEMES:
            key, where = (width, theme), f"{width} wide, {theme}"
            p = drawn.probe.get(key) or {}
            if not p.get("done"):
                fails.append(f"{where}: the page did not finish drawing" + (f" ({p['late']})" if p.get("late") else ""))
                continue
            fails += [f"{where}: console error: {e}" for e in p.get("errors") or []]
            fails += [f"{where}: failed load: {u}" for u in p.get("failed") or []]
            if int(p.get("scroll_width") or 0) > int(p.get("inner_width") or 0):
                wide = ", ".join(p.get("too_wide") or [])
                fails.append(f"{where}: sideways scroll ({p.get('scroll_width')} wide in {p.get('inner_width')})"
                             + (f": {wide}" if wide else ""))
            if int(p.get("empty_charts") or 0):
                fails.append(f"{where}: {p['empty_charts']} chart(s) drew nothing")
            for s in p.get("periods") or []:
                if s.get("shown") != s.get("id") or int(s.get("errors") or 0):
                    fails.append(f"{where}: the year switch to {s.get('id')} did not work")
            if key not in drawn.shots:
                fails.append(f"{where}: no screenshot was made"
                             + (f" ({p['shot_late']})" if p.get("shot_late") else ""))
            elif drawn.colour_pixels.get(key):
                fails.append(f"{where}: {drawn.colour_pixels[key]} colour pixel(s)")
    return fails + views_problems(drawn)                           # AT-7.5: expanded, drawer (gap 3.8)


def o7_problems(drawn: Drawn) -> list[str]:
    """04 §15 O7 in the browser: the page's own self-test ran and passed at every width and theme, and (06 UI-D04,
    R-091) on every view of the year switch, re-run by the probe after each switch (PG.checkView)."""
    if drawn.not_run:
        return []
    fails = []
    for key, st in drawn.self_test.items():
        where = f"{key[0]} wide, {key[1]}"
        if st is None:
            fails.append(f"{where}: the page's self-test did not run")
        elif not st.get("passed"):
            fails.append(f"{where}: the page's self-test failed: "
                         + ", ".join(sorted({str(f.get('rule')) for f in st.get('failures') or []})))
    for key, p in drawn.probe.items():
        where = f"{key[0]} wide, {key[1]}"
        for s in (p or {}).get("periods") or []:
            st = s.get("self_test")
            if st is None:
                fails.append(f"{where}: the page's self-test did not run on the view of {s.get('id')}")
            elif not st.get("passed"):
                fails.append(f"{where}: the view of {s.get('id')} failed the page's self-test: "
                             + ", ".join(sorted({str(r) for r in st.get("rules") or []})))
    return fails


def _shown(v) -> str | None:
    return v if isinstance(v, str) and v.strip() else None


def drawer_problems(drawn: Drawn, spec: dict, provenance: dict) -> list[str]:
    """06 U-REC-10 in the browser (plan 2026-11-27 gap 3.5, owner's choice (a)): every proof item of the Solution
    panel was clicked on the drawn page and its "where this number came from" drawer opened with no console error,
    showing what provenance.json holds for it: the definition, the check, and one place per record, each naming the
    file and the characters printed there. The clicked items are exactly the spec's proof items that carry a prov."""
    if drawn.not_run:
        return []
    entries = (provenance or {}).get("entries") or {}
    want: list[str] = []
    for act in ((spec or {}).get("solutions_panel") or {}).get("actions") or []:
        for item in act.get("proof") or []:
            prov = item.get("prov") or ((item.get("figure") or {}).get("prov") if item.get("figure") else None)
            if prov:
                want.append(str(prov))
    fails: list[str] = []
    for key, p in sorted(drawn.probe.items()):
        where = f"{key[0]} wide, {key[1]}"
        if not p.get("done"):
            continue                                                     # O5 reports a page that did not finish
        got = p.get("proofs")
        if got is None:
            fails.append(f"{where}: the proof items were not clicked")
            continue
        clicked = [str(o.get("prov") or "") for o in got]
        if sorted(clicked) != sorted(want):
            fails.append(f"{where}: {len(clicked)} proof item(s) open a drawer on the page, the spec has {len(want)}")
        for o in got:
            prov = str(o.get("prov") or "")
            entry = entries.get(prov)
            if not o.get("open"):
                fails.append(f"{where}: the proof item {prov or '(no id)'} opened no drawer")
                continue
            if int(o.get("errors") or 0):
                fails.append(f"{where}: opening the proof item {prov} gave a console error")
            if entry is None:
                fails.append(f"{where}: the proof item {prov or '(no id)'} has no entry in provenance.json")
                continue
            definition = _shown(entry.get("definition")) or _shown(entry.get("meaning")) or _shown(entry.get("label"))
            if (o.get("definition") or None) != definition:
                fails.append(f"{where}: the drawer of {prov} does not show its definition")
            if isinstance(entry.get("check"), str) and (o.get("check") or None) != _shown(entry.get("check")):
                fails.append(f"{where}: the drawer of {prov} does not show its check")
            if o.get("kind") == "place":
                recs = entry.get("records") or []
                places = list(o.get("places") or [])
                if len(places) != len(recs):
                    fails.append(f"{where}: the drawer of {prov} shows {len(places)} place(s), provenance.json has "
                                 f"{len(recs)}")
                for text, rec in zip(places, recs):
                    if str(rec.get("file") or "") not in text or (
                            rec.get("printed") and f"“{rec['printed']}”" not in text):
                        fails.append(f"{where}: the drawer of {prov} does not name the file and the printed value")
    return list(dict.fromkeys(fails))


_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _RadarReader(HTMLParser):
    """Block 6 as the browser drew it: per item the headline, the figure, the proof values and the next step (the text
    a person reads: aria-hidden letters and screen-reader-only words are left out)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict] | None = None
        self.stack: list[dict] = []

    def _skipping(self) -> bool:
        return any(e["skip"] for e in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = set((a.get("class") or "").split())
        e = {"tag": tag, "cls": cls, "caps": [], "skip": a.get("aria-hidden") == "true" or "sr-only" in cls
             or tag in ("script", "style", "svg") or "hidden" in a}
        inside = {c for x in self.stack for c in x["cls"]}
        if "pgd-radar" in cls and tag == "ol":
            self.items = [] if self.items is None else self.items
        if "pgd-radar__i" in cls and self.items is not None:
            self.items.append({"headline": "", "figure": "", "next": None, "proof": []})
            e["caps"].append("item")
        item = self.items[-1] if self.items and "pgd-radar__i" in inside | cls else None
        if item is not None and not self._skipping():
            if "pgd-radar__h" in cls:
                e["caps"].append("headline")
            elif "pgd-radar__fig" in cls:
                e["caps"].append("figure")
            elif tag == "p" and "pgd-radar__next" in inside and "pgd-muted" not in cls and item["next"] is None:
                item["next"] = ""
                e["caps"].append("next")
            elif "pgd-fig" in cls and "pgd-proof__list" in inside and not any(
                    "proof" in x["caps"] for x in self.stack):
                li = next((x for x in reversed(self.stack) if x["tag"] == "li"), None)
                if li is not None and not li.get("proof_seen"):
                    li["proof_seen"] = True
                    item["proof"].append("")
                    e["caps"].append("proof")
        if tag not in _VOID_TAGS:
            self.stack.append(e)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self._skipping() or not self.items:
            return
        caps = {c for e in self.stack for c in e["caps"]}
        item = self.items[-1]
        for key in ("headline", "figure", "next"):
            if key in caps:
                item[key] = (item[key] or "") + data
        if "proof" in caps:
            item["proof"][-1] += data


class _ForecastReader(HTMLParser):
    """Block 5b as the browser drew it: every value the page marked with `data-fc` (and, in a `data-fc-list` proof
    list, each item's printed figure), in drawn order, as the text a person reads (aria-hidden letters and
    screen-reader-only words are left out)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found = False
        self.texts: list[list[str]] = []
        self.stack: list[dict] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = set((a.get("class") or "").split())
        e = {"tag": tag, "cap": None, "skip": a.get("aria-hidden") == "true" or "sr-only" in cls
             or tag in ("script", "style", "svg") or "hidden" in a, "list": a.get("data-fc-list")}
        if "pgd-fc" in cls and tag == "div":
            self.found = True
        capturing = any(x["cap"] is not None for x in self.stack)
        if not capturing and not any(x["skip"] for x in self.stack):
            lst = next((x["list"] for x in reversed(self.stack) if x["list"]), None)
            if a.get("data-fc"):
                e["cap"] = len(self.texts)
                self.texts.append([a["data-fc"], ""])
            elif lst and "pgd-fig" in cls:
                li = next((x for x in reversed(self.stack) if x["tag"] == "li"), None)
                if li is not None and not li.get("seen"):
                    li["seen"] = True
                    e["cap"] = len(self.texts)
                    self.texts.append([lst, ""])
        if tag not in _VOID_TAGS:
            self.stack.append(e)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if any(x["skip"] for x in self.stack):
            return
        cap = next((x["cap"] for x in self.stack if x["cap"] is not None), None)
        if cap is not None:
            self.texts[cap][1] += data


def whats_coming_drawn(html: str) -> list[tuple[str, str]] | None:
    """Block 5b's marked texts as drawn, [(key, text)] in drawn order (None when the page drew no block 5b): the
    list `crosscheck.checks.g6_6_drawn` compares with spec.json and section 2a."""
    r = _ForecastReader()
    r.feed(html or "")
    if not r.found:
        return None
    return [(k, " ".join(t.split())) for k, t in r.texts]


def radar_drawn(html: str) -> list[dict] | None:
    """Block 6's items as drawn (None when the page drew no block 6), each {order, headline, figure: {display},
    proof: [{display}], next}, in the drawn order: the shape `content.radar_problems` compares with section 2."""
    r = _RadarReader()
    r.feed(html or "")
    if r.items is None:
        return None
    norm = lambda s: " ".join(str(s or "").split())
    return [{"order": str(n), "headline": norm(i["headline"]), "figure": {"display": norm(i["figure"])},
             "proof": [{"display": norm(p)} for p in i["proof"] if norm(p)], "next": norm(i["next"])}
            for n, i in enumerate(r.items, 1)]
