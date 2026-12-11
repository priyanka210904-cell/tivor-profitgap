"""The `docread` sandbox: legacy Word `.doc` files read directly by two engines, each in a fresh locked-down process
(CLAUDE.md §9.2 item 112; 02 §6.1; 04 §5.6). Nothing is converted.

    result = run("docexact", data)      # or "poi_hwpf"
    result["inventory"]                  # the cell inventory (same shape as the .docx reader's, locator kind "doc")
    result["run"]                        # the `doc_engine_runs` row: engine, version, role, sandbox run id, hashes,
                                         # stories found, characters total / accounted for, char check passed

Each run is a new process: no inherited environment (no secrets, no database or storage credentials), its own empty
working directory that is deleted afterwards, a 60-second CPU limit and wall clock, 1 GB of memory (the JVM's heap is
capped with -Xmx), a small file-size limit, and no network when the host allows it (nsjail when installed, otherwise
`unshare -rn`; the deployed service also denies egress at the network layer, 02 §6.1). `sandbox_level` in the run
records which isolation was really in force; it is never claimed beyond what ran.

Engine A is Apache POI HWPF (services/docread/poi, a jar built into the docread image). When the jar is not installed
the engine is unavailable and says so: it is never replaced by the other engine (two engines must read the bytes).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from pg.core import inventory

CPU_SECONDS = 60
MEMORY_BYTES = 1 << 30
ROLES = {"poi_hwpf": "primary", "docexact": "second"}          # 02 §6.1 default; Phase 4 may swap on measurement
PG_ROOT = str(Path(__file__).resolve().parents[2])             # packages/py


class EngineUnavailable(RuntimeError):
    pass


def poi_jar() -> str | None:
    jar = os.environ.get("DOCREAD_POI_JAR") or "/opt/docread/docread-poi.jar"
    return jar if Path(jar).is_file() and shutil.which("java") else None


def _command(engine: str) -> list[str]:
    if engine == "docexact":
        return [sys.executable, "-I", "-S", "-c",
                f"import sys; sys.path[:0] = {[PG_ROOT] + [p for p in sys.path if p and Path(p).is_dir()]!r}; "
                "from pg.docread.docexact_main import main; main()"]
    if engine == "poi_hwpf":
        jar = poi_jar()
        if jar is None:
            raise EngineUnavailable("engine A for .doc (Apache POI HWPF) is not installed in this build: the docread "
                                    "image builds it from services/docread/poi")
        return [shutil.which("java"), "-Xmx700m", "-Xss2m", "-XX:+UseSerialGC", "-Djava.awt.headless=true",
                "-jar", jar]
    raise ValueError(f"unknown .doc engine {engine!r}")


def _isolation() -> tuple[list[str], str]:
    if shutil.which("nsjail"):
        return ["nsjail", "--mode", "o", "--quiet", "--disable_proc", "--iface_no_lo", "--rlimit_as", "inf",
                "--time_limit", str(CPU_SECONDS), "--bindmount_ro", "/", "--"], "nsjail"
    if shutil.which("unshare"):
        try:
            ok = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            return ["unshare", "-rn"], "process+no_network"
    return [], "process"


def _limits(engine: str):
    def apply():
        import resource
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        resource.setrlimit(resource.RLIMIT_FSIZE, (16 << 20, 16 << 20))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        if engine != "poi_hwpf":                    # the JVM reserves address space far beyond its heap: -Xmx caps it
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    return apply


def _posix() -> bool:
    return os.name == "posix"


def run(engine: str, data: bytes, file_sha256: str | None = None) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    if file_sha256 and file_sha256 != sha:
        raise ValueError("the bytes are not the original file (sha256 differs)")
    run_id = f"dr_{uuid.uuid4().hex[:16]}"
    if not _posix():                       # the sandbox needs Linux process limits (02 §6.1); never read a client
        return _refused(engine, sha, run_id, "none",   # .doc outside it: refused, stated, never a crash
                        "the .doc reader runs only in its sandbox on the Linux server; runs in CI or Codespaces")
    command = _command(engine)
    prefix, level = _isolation()
    work = tempfile.mkdtemp(prefix="docread-")
    try:
        proc = subprocess.run(prefix + command, input=data, capture_output=True, timeout=CPU_SECONDS + 5, cwd=work,
                              env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": work, "TMPDIR": work},
                              preexec_fn=_limits(engine), check=False)
    except subprocess.TimeoutExpired:
        return _refused(engine, sha, run_id, level, f"the {engine} engine ran out of time ({CPU_SECONDS} s)")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        return _refused(engine, sha, run_id, level, f"the {engine} engine stopped (exit {proc.returncode})")
    out = json.loads(proc.stdout.decode("utf-8"))
    engine_name = ("A:" if ROLES[engine] == "primary" else "B:") + out["engine_version"]
    rows = [({"part": r["part"], "line": r["line"]}, [(t, extra) for t, extra in r["cells"]]) for r in out["rows"]]
    inv = inventory.build(engine_name, sha, "doc", "", rows, out["flags"])
    for cell in inv["cells"].values():                 # a parse problem the engine already flagged is not added twice
        cell["flags"] = list(dict.fromkeys(cell["flags"]))
    st = out["stats"]
    accounted = st["printed"] + st["not_printed"] + st["structure_marks"]
    failed = any(f["code"] == "char_accounting_failed" for f in out["flags"])
    body = json.dumps(inv, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return {"inventory": inv, "error": out.get("error"),
            "run": {"engine": engine, "engine_version": out["engine_version"], "role": ROLES[engine],
                    "sandbox_run_id": run_id, "sandbox_level": level, "input_sha256": sha,
                    "output_sha256": hashlib.sha256(body).hexdigest(), "stories_found": st["stories_found"],
                    "chars_total": st["chars_total"], "chars_accounted": accounted,
                    "char_check_passed": accounted == st["chars_total"] and not failed and not out.get("error")}}


def _refused(engine: str, sha: str, run_id: str, level: str, reason: str) -> dict:
    from pg.core.flags import flag
    prefix = "A:" if ROLES[engine] == "primary" else "B:"
    inv = inventory.build(f"{prefix}{engine}", sha, "doc", "", [], [flag("excluded_row", reason)])
    return {"inventory": inv, "error": reason,
            "run": {"engine": engine, "engine_version": "?", "role": ROLES[engine], "sandbox_run_id": run_id,
                    "sandbox_level": level, "input_sha256": sha, "output_sha256": "", "stories_found": [],
                    "chars_total": 0, "chars_accounted": 0, "char_check_passed": False}}
