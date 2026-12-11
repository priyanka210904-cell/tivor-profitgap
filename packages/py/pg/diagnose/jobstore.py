"""Canonical JSON and its hash, as the red team (pg.attack) records them. The file-based Diagnose job store that lived
here (job folders under testdata/e2e, state under .work/jobs) was retired on 2026-12-02 (owner: one pipeline).
"""
import hashlib
import json


def canon_json(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha(obj):
    return hashlib.sha256(canon_json(obj).encode("utf-8")).hexdigest()
