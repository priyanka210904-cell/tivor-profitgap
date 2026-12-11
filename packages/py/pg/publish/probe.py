"""Step 15 outside probes (gate G7; 04 §18.1 item 3, §18.3 SH-T01 / SH-T02 / SH-T04; 02 §13.3).

Two halves:

    scan_bundle(bundle_dir, figures)          the shell bundle itself: secrets, server code, environment reads,
                                              client figures (pure; reads files only)
    http_probes(fetch, job_code, cookie, approved, bundle)
                                              logged-out page and data requests, the data a signed-in probe
                                              account is served (hash = approved), and no stale deploy

`fetch(path, cookie)` -> Response(status, headers, body) is the only network door. In local development and the
tests it is the in-process API app (`in_process_fetcher`); with SHIP_PROBE_API_URL set it is plain HTTP to that
host (`http_fetcher`). Every check is {check_id, pass, note}; a check that could not run is `pass: False` with the
reason, never a pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[4]
TEXT_SUFFIXES = {".html", ".htm", ".js", ".mjs", ".cjs", ".ts", ".css", ".json", ".map", ".txt", ".svg", ".xml",
                 ".webmanifest", ""}
SKIP_DIRS = {"node_modules", ".vite", ".turbo"}

# The secret shapes of development-and-testing/scripts/rules.py (gitleaks' common rules), kept here because the
# product image does not ship development-and-testing/. Default, owner can change.
SECRET_PATTERNS = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("API key (sk-)", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("Slack token", re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("JSON web token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("assigned secret", re.compile(r"""(?i)\b[A-Z0-9_]*(?:SECRET|PASSWORD|PRIVATE_KEY|API_KEY)[A-Z0-9_]*\s*[:=]\s*["'][^"'\s]{8,}["']""")),
]
# Server code inside a static bundle: a serverless handler or a route file (04 §18.1 item 1, 02 §13.3 "No server code").
SERVER_CODE = re.compile(r"export\s+(?:default\s+)?(?:async\s+)?function\s+(?:handler|GET|POST|PUT|PATCH|DELETE)\s*\("
                         r"|module\.exports\s*=\s*(?:async\s*)?\(\s*req\s*,\s*res\s*\)"
                         r"|export\s+const\s+config\s*=\s*\{\s*runtime")
ENV_READ = re.compile(r"\bprocess\.env\b|\bimport\.meta\.env\.(?!MODE\b|DEV\b|PROD\b|BASE_URL\b|SSR\b)[A-Z_]+")


@dataclass
class Bundle:
    root: Path
    built: bool                       # True: a built bundle (dist); False: the shell's source files (no build here)
    files: dict[str, bytes] = field(default_factory=dict)

    @property
    def index_sha(self) -> str | None:
        data = self.files.get("index.html")
        return None if data is None else hashlib.sha256(data).hexdigest()

    @property
    def what(self) -> str:
        return "the built bundle" if self.built else "the shell's source files (no built bundle here)"


def bundle_dir() -> tuple[Path, bool]:
    """DASHBOARD_BUNDLE_DIR, else apps/dashboard/dist when it was built, else the shell's sources (apps/dashboard)."""
    env = os.environ.get("DASHBOARD_BUNDLE_DIR")
    if env:
        return Path(env), True
    dist = REPO / "apps" / "dashboard" / "dist"
    if (dist / "index.html").exists():
        return dist, True
    return REPO / "apps" / "dashboard", False


def load_bundle(root: Path | None = None, built: bool | None = None) -> Bundle:
    if root is None:
        root, built = bundle_dir()
    out = Bundle(Path(root), bool(built))
    if not out.root.exists():
        return out
    for p in sorted(out.root.rglob("*")):
        rel = p.relative_to(out.root)
        if not p.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        out.files[rel.as_posix()] = p.read_bytes()
    return out


def figure_strings(data_json: bytes) -> set[str]:
    """The client's figures as they could appear in a bundle: every `display` / `displayShort` string of the approved
    data.json, and each amount's whole-number digits when they are at least 5 digits long (shorter digit runs occur
    in any code). Default, owner can change."""
    try:
        doc = json.loads(data_json)
    except (ValueError, UnicodeDecodeError):
        return set()
    found: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            if "amount" in node and "display" in node:
                for key in ("display", "displayShort"):
                    v = node.get(key)
                    if isinstance(v, str) and re.search(r"\d", v):
                        found.add(v)
                amount = node.get("amount")
                if isinstance(amount, str):
                    digits = amount.lstrip("-").split(".")[0]
                    if len(digits) >= 5 and digits.isdigit():
                        found.add(digits)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(doc)
    return found


def _text(files: dict[str, bytes]) -> dict[str, str]:
    return {name: data.decode("utf-8", "replace") for name, data in files.items()
            if Path(name).suffix.lower() in TEXT_SUFFIXES}


def scan_bundle(bundle: Bundle, figures: set[str]) -> list[dict]:
    """G7 bundle checks (SH-T04): no secret, no server code or /api route, no environment read, no client figure."""
    if not bundle.files:
        return [{"check_id": f"bundle:{k}", "pass": False, "note": f"no dashboard shell found at {bundle.root.name}; "
                 "the bundle checks could not run"} for k in ("secrets", "no_server_code", "no_env", "no_figures")]
    texts = _text(bundle.files)
    secrets = sorted({f"{n} in {name}" for name, t in texts.items() for n, rx in SECRET_PATTERNS if rx.search(t)})
    routes = sorted(name for name in bundle.files
                    if Path(name).parts[0] in ("api", "functions") or name.startswith(".vercel/output/functions"))
    routes += sorted(f"server code in {name}" for name, t in texts.items() if SERVER_CODE.search(t))
    vercel = texts.get("vercel.json")
    if vercel:
        try:
            conf = json.loads(vercel)
        except ValueError:
            conf = {}
        if conf.get("functions") or any(str(r.get("destination", "")).startswith("/api")
                                        for r in conf.get("rewrites") or [] if isinstance(r, dict)):
            routes.append("vercel.json declares functions or /api rewrites")
    env = sorted(name for name, t in texts.items() if not name.endswith(".map") and ENV_READ.search(t))
    hits = sorted({name for name, t in texts.items() for f in figures if f and f in t})
    what = bundle.what
    return [
        {"check_id": "bundle:secrets", "pass": not secrets,
         "note": f"no secret shapes in {what}" if not secrets else "secret shapes found: " + "; ".join(secrets[:5])},
        {"check_id": "bundle:no_server_code", "pass": not routes,
         "note": f"no functions or /api routes in {what}" if not routes else "server code: " + "; ".join(routes[:5])},
        {"check_id": "bundle:no_env", "pass": not env,
         "note": f"no environment reads in {what}" if not env else "environment reads in: " + ", ".join(env[:5])},
        {"check_id": "bundle:no_figures", "pass": not hits,
         "note": (f"none of the job's {len(figures)} figure strings is in {what}" if not hits
                  else "client figures found in: " + ", ".join(hits[:5]))},
    ]


# --- HTTP probes ---------------------------------------------------------------------------------------------

@dataclass
class Response:
    status: int
    headers: dict
    body: bytes


Fetch = Callable[[str, str | None], Response]
DATA_FILES = ("data.json", "provenance.json", "spec.json")


def in_process_fetcher() -> Fetch:
    """The API app in this process (local development and tests): the same routes the real host serves."""
    from fastapi.testclient import TestClient

    from pg.auth.config import SESSION_COOKIE
    from services.api.main import create_app

    client = TestClient(create_app(), base_url="http://api.local", follow_redirects=False)

    def fetch(path: str, cookie: str | None) -> Response:
        headers = {"Cookie": f"{SESSION_COOKIE}={cookie}"} if cookie else {}
        r = client.get(path, headers=headers)
        return Response(r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content)

    return fetch


def http_fetcher(base_url: str) -> Fetch:
    import httpx

    from pg.auth.config import SESSION_COOKIE

    def fetch(path: str, cookie: str | None) -> Response:
        headers = {"Cookie": f"{SESSION_COOKIE}={cookie}"} if cookie else {}
        r = httpx.get(base_url.rstrip("/") + path, headers=headers, follow_redirects=False, timeout=20)
        return Response(r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content)

    return fetch


def default_fetcher() -> Fetch:
    url = os.environ.get("SHIP_PROBE_API_URL")
    return http_fetcher(url) if url else in_process_fetcher()


def data_paths(job_code: str) -> list[str]:
    return [f"/v1/dashboards/{job_code}"] + [f"/v1/dashboards/{job_code}/{n}" for n in DATA_FILES]


def page_paths(job_code: str) -> list[str]:
    return [f"/j/{job_code}", f"/j/{job_code}/"]


def logged_out(fetch: Fetch, job_code: str) -> list[dict]:
    """SH-T01: every data address answers 401 and every page a 302 to the sign-in page; never 200."""
    bad = []
    for path in data_paths(job_code):
        r = fetch(path, None)
        if r.status != 401:
            bad.append(f"{path} answered {r.status}, not 401")
    for path in page_paths(job_code):
        r = fetch(path, None)
        if r.status != 302 or "/login" not in r.headers.get("location", ""):
            bad.append(f"{path} answered {r.status}, not a redirect to the sign-in page")
    return [{"check_id": "logged_out_blocked", "pass": not bad,
             "note": "signed out: the data addresses answer 401 and the pages redirect to the sign-in page"
                     if not bad else "; ".join(bad)}]


def signed_in(fetch: Fetch, job_code: str, cookie: str, approved: dict[str, str], efm_sha: str,
              bundle: Bundle) -> list[dict]:
    """What a signed-in probe account is served: each file's hash = the approved hash (SH-T02), the locked-numbers
    fingerprint = the approved one, and the shell and data are the latest approved versions (no stale deploy)."""
    checks = []
    for name in DATA_FILES:
        want = approved.get(name)
        r = fetch(f"/v1/dashboards/{job_code}/{name}", cookie)
        if want is None:
            ok = r.status == 404
            checks.append({"check_id": f"served:{name}", "pass": ok,
                           "note": f"no approved {name}, and none is served" if ok
                           else f"{name} is served ({r.status}) though none was approved"})
            continue
        got = hashlib.sha256(r.body).hexdigest() if r.status == 200 else None
        checks.append({"check_id": f"served:{name}", "pass": got == want,
                       "note": f"{name} served to the probe account matches the approved fingerprint {want[:12]}"
                       if got == want else (f"{name} answered {r.status}" if got is None
                                            else f"{name} fingerprint {got[:12]} differs from the approved {want[:12]}")})
    r = fetch(f"/v1/dashboards/{job_code}", cookie)
    try:
        manifest = json.loads(r.body) if r.status == 200 else {}
    except ValueError:
        manifest = {}
    checks.append({"check_id": "served:locked_numbers", "pass": manifest.get("efm_sha256") == efm_sha,
                   "note": "the served locked-numbers fingerprint is the approved one"
                   if manifest.get("efm_sha256") == efm_sha else
                   f"served locked-numbers fingerprint {str(manifest.get('efm_sha256'))[:12]} is not the approved one"})
    page = fetch(f"/j/{job_code}", cookie)
    shell = hashlib.sha256(page.body).hexdigest() if page.status == 200 else None
    fresh = shell is not None and shell == bundle.index_sha and manifest.get("current") is True
    checks.append({"check_id": "no_stale_deploy", "pass": fresh,
                   "note": "the served shell is the current one and the served data is the latest approved version"
                   if fresh else (f"the dashboard page answered {page.status} when signed in" if shell is None else
                                  "the served shell differs from the current one" if shell != bundle.index_sha else
                                  "the served publication is not the latest approved one")})
    return checks
