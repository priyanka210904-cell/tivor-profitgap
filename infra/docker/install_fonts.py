"""Unpack the playbook's fonts into the server image (Task FU, 2026-11-22; run only by Dockerfile.server).

Inter 4.1 (rsms/inter) and IBM Plex Mono 2.5.0 (IBM/plex), both SIL Open Font License, from their official release
zips. The Dockerfile checks each zip's SHA-256 before this runs. Only the static TTFs of the two families and each
licence are kept (the licence must travel with the fonts, OFL §2). Fails loudly if a font it needs is missing.

    python -I install_fonts.py <inter.zip> <plex-mono.zip> <font dir>
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

PICKS = (
    (r"extras/ttf/Inter-[A-Za-z]+\.ttf", "LICENSE.txt", "Inter-OFL.txt", "Inter-Regular.ttf"),
    (r"ibm-plex-mono/fonts/complete/ttf/IBMPlexMono-[A-Za-z]+\.ttf", "ibm-plex-mono/LICENSE.txt",
     "IBMPlexMono-OFL.txt", "IBMPlexMono-Regular.ttf"),
)


def main(inter_zip: str, plex_zip: str, out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for path, (pattern, licence, licence_out, must) in zip((inter_zip, plex_zip), PICKS):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if re.fullmatch(pattern, n)]
            for n in names:
                (out / Path(n).name).write_bytes(z.read(n))
            (out / licence_out).write_bytes(z.read(licence))
        if not (out / must).is_file():
            raise SystemExit(f"{must} is missing from {path}")
        print(f"{path}: {len(names)} fonts")


if __name__ == "__main__":
    main(*sys.argv[1:4])
