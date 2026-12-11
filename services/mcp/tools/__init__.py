"""MCP tools, one module per catalogue group (03 §8). Importing this package registers them on `mcp`."""

from services.mcp.tools import (briefs, confirm, identity, jobs, jobwork, partner_submit, questions, recipe, scope,
                               session, signoff, submit, work)  # noqa: F401
from services.mcp.tools import poll, problems  # noqa: F401  (Phase 3 part C: #82, #86)
from services.mcp.tools import matching  # noqa: F401  (sub-step 8a: #136, #137, #138; harshan, 8a.6)
from services.mcp.tools import labels  # noqa: F401  (step 7: #39, #40; harshan, deviation D16)
from services.mcp.tools import view_links  # noqa: F401  (#26, #103; harshan, S7-3)
from services.mcp.tools import radar  # noqa: F401  (Prescribe P2-b: #120; #119 is in partner_submit)
from services.mcp.tools import solutions  # noqa: F401  (Prescribe P3-b: #111-#113, #116-#118, #124-#126)
from services.mcp.tools import forecasts  # noqa: F401  (Prescribe P4-c: #127-#131, #133-#135; #132 is in partner_submit)
from services.mcp.tools import compute  # noqa: F401  (#38, #41; harshan, steps 6-8 gaps 2026-10-29)
from services.mcp.tools import admin  # noqa: F401  (#75-#79, #84, #94, #95, #101; identity #2, #4-#7 are in identity)
from services.mcp.tools import client_files  # noqa: F401  (#15-#19, #24, #25, #85, #88, #89, #96, #99, #100)
from services.mcp.tools import pipeline_decisions  # noqa: F401  (#32-#37, #46, #60, #83, #102, #104, #105; #93 in partner_submit)
from services.mcp.tools import outputs  # noqa: F401  (#47, #48, #50-#53, #97, #98; kamal/mcp batch)
from services.mcp.tools import explore  # noqa: F401  (#72-#74)
from services.mcp.tools import dashboard  # noqa: F401  (#107-#110)
from services.mcp.tools import proactive  # noqa: F401  (#106, #121-#123)
from services.mcp.tools import playbook_edit  # noqa: F401  (#139, #140; Task H item 1, owner 2026-11-22)
from services.mcp.tools import rediagnosis  # noqa: F401  (quarterly re-check: #141-#143, provisional; change request 2026-11-22)
from services.mcp.tools import ext_sources  # noqa: F401  (outside sources: #172, #174; change request 2026-11-22 B1-B4)
