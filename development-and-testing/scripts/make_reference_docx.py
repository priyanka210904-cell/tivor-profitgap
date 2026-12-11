"""Rebuild (or check) the Tivor reference.docx that pandoc uses for the playbook's Word file (04-PIPELINE.md §17.2).

    python development-and-testing/scripts/make_reference_docx.py           # rewrites packages/py/pg/render/assets/reference.docx
    python development-and-testing/scripts/make_reference_docx.py --check   # exit 1 when the committed file is stale

The content is made by pg.render.reference_docx (standard library only); run this after changing that module and
commit the asset with it. development-and-testing/tests/render/test_playbook_skeleton.py fails when they differ.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "py"))

from pg.render.reference_docx import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
