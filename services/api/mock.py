"""Mock data: two synthetic clients and jobs, two files and fake numbers. All made up; never add real client data.

The Indian demo job (listed first) runs on development-and-testing/testdata/sample_in, the pack's Indian synthetic set (06 §3.5 G-IN; owner
choice 2026-10-16: steps 7 and 8 run on the pack's Indian data); the US demo job is kept as it was.

Used by the mock API routes and by `python app.py seed`. Kept in memory, so API changes reset on restart.
Dev 2 replaces this with database queries, one route at a time.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from pg.core.env import setting
from pg.core.format import fmt
from services.orchestrator.steps import PLACEHOLDER, STEPS

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_DIR = REPO_ROOT / "development-and-testing" / "testdata" / "synthetic" / "corpus"
SYNTHETIC_CSV_DIR = REPO_ROOT / "development-and-testing" / "testdata" / "synthetic" / "csv"

# Fixed ids so the mock API and the seeded database rows match.
USERS = [
    {"id": "00000000-0000-4000-8000-000000000001", "email": "admin@tivor.local", "display_name": "Demo Admin", "roles": ["admin"]},
    {"id": "00000000-0000-4000-8000-000000000002", "email": "analyst@tivor.local", "display_name": "Demo Analyst", "roles": ["analyst"]},
    {"id": "00000000-0000-4000-8000-000000000003", "email": "reviewer@tivor.local", "display_name": "Demo Reviewer", "roles": ["reviewer"]},
    {"id": "00000000-0000-4000-8000-000000000004", "email": "builder@tivor.local", "display_name": "Demo Builder", "roles": ["builder"]},
]
ADMIN_ID, ANALYST_ID, REVIEWER_ID = USERS[0]["id"], USERS[1]["id"], USERS[2]["id"]

CLIENT_ID = "00000000-0000-4000-8000-0000000000c1"
JOB_ID = "00000000-0000-4000-8000-0000000000a1"
CLIENT_IN_ID = "00000000-0000-4000-8000-0000000000c2"   # = development-and-testing/testdata/sample_in/job.json
JOB_IN_ID = "00000000-0000-4000-8000-0000000000a2"
FILE_BANK_ID = "00000000-0000-4000-8000-0000000000f1"
FILE_PL_ID = "00000000-0000-4000-8000-0000000000f2"
FILE_CSV_ID = "00000000-0000-4000-8000-0000000000f3"
FILE_PDF_ID = "00000000-0000-4000-8000-0000000000f4"

CLIENTS = {
    CLIENT_IN_ID: {
        "id": CLIENT_IN_ID,
        "code": "C-DEMO-IN",
        "name": "Demo Exports Pvt Ltd (synthetic)",
        "country": "IN",
        "industry_group": "agro_exports",
        "currency": "INR",
        "fy_start_month": 4,
        "is_synthetic": True,
    },
    CLIENT_ID: {
        "id": CLIENT_ID,
        "code": "C-DEMO",
        "name": "Demo Supplies Inc. (synthetic)",
        "country": "US",
        "industry_group": "wholesale",
        "currency": "USD",
        "fy_start_month": 1,
        "locale": {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"},
        "is_synthetic": True,
    }
}

FILES = {
    FILE_BANK_ID: {"id": FILE_BANK_ID, "job_id": JOB_ID, "name": "summit_checking_statement_dec2023.pdf",
                   "format": "pdf", "kind_detected": "bank_statement", "trust": "not_started"},
    FILE_PL_ID: {"id": FILE_PL_ID, "job_id": JOB_ID, "name": "profit_and_loss_by_month_2023.xlsx",
                 "format": "xlsx", "kind_detected": "profit_and_loss", "trust": "not_started"},
    FILE_CSV_ID: {"id": FILE_CSV_ID, "job_id": JOB_ID, "name": "demo_checking_statement_jan2024.csv",
                  "format": "csv", "kind_detected": "bank_statement", "trust": "not_started",
                  "source": SYNTHETIC_CSV_DIR / "demo_checking_statement_jan2024.csv"},
    FILE_PDF_ID: {"id": FILE_PDF_ID, "job_id": JOB_ID, "name": "demo_checking_statement_jan2024.pdf",
                  "format": "pdf", "kind_detected": "bank_statement", "trust": "not_started", "twin_of": FILE_CSV_ID,
                  "source": SYNTHETIC_CSV_DIR.parent / "pdf" / "demo_checking_statement_jan2024.pdf"},
}
# The rest of the synthetic corpus (development-and-testing/testdata/synthetic/corpus), so every reader and check can be tried in the console.
CORPUS = [("trial_balance_2023.xlsx", "trial_balance"), ("qb_general_ledger_2023.xlsx", "general_ledger"),
          ("sales_register_2023.xlsx", "sales_register"), ("balance_sheet_2023.pdf", "balance_sheet"),
          ("credit_union_statement_feb2024.docx", "bank_statement"), ("ap_ledger_coastal_packaging_2023.docx", "account_ledger"),
          ("meridian_card_statement_may2024.pdf", "credit_card_statement"),
          ("pacific_business_checking_apr2024.pdf", "bank_statement"), ("scanned_statement_apr2024.pdf", "bank_statement")]
for _n, (_name, _kind) in enumerate(CORPUS, 5):
    _id = f"00000000-0000-4000-8000-0000000000{_n:02x}"
    FILES[_id] = {"id": _id, "job_id": JOB_ID, "name": _name, "format": _name.rsplit(".", 1)[1], "kind_detected": _kind,
                  "trust": "not_started"}

JOBS = {
    JOB_IN_ID: {
        "id": JOB_IN_ID,
        "code": "J-DEMO-IN-0001",
        "client_id": CLIENT_IN_ID,
        "owner_id": ANALYST_ID,
        "reviewer_id": REVIEWER_ID,
        "problem": "Where is the money going, and how much of what customers owe has come in? (synthetic demo)",
        "status": "waiting_files",
        "steps": {s.no: "ready" if s.no == 0 else "locked" for s in STEPS},
    },
    JOB_ID: {
        "id": JOB_ID,
        "code": "J-DEMO-0001",
        "client_id": CLIENT_ID,
        "owner_id": ANALYST_ID,
        "reviewer_id": REVIEWER_ID,
        "problem": "Why did the margin fall in FY2023? (synthetic demo)",
        "status": "waiting_files",
        "steps": {s.no: "ready" if s.no == 0 else "locked" for s in STEPS},
    }
}


FILES_NOTE = ("Uploaded files are kept, but not read yet: reading files (steps 0 to 5) is not built. "
              "Only the files listed as used by the numbers are read.")
def file_path(f: dict) -> Path:
    """Where a file's bytes are: an upload is stored under FILES_DIR by its SHA-256; demo files come from testdata."""
    if f.get("sha256"):
        return Path(setting("FILES_DIR", "data/files")) / f["sha256"]
    return Path(f.get("source") or SYNTHETIC_DIR / f["name"])


def job_context(job: dict) -> dict:
    """What the steps need: the job, its files (with where to read them) and its client (currency, locale)."""
    files = [{"id": f["id"], "name": f["name"], "format": f["format"], "path": str(file_path(f)),
              **({"twin_of": f["twin_of"]} if f.get("twin_of") else {})}
             for f in FILES.values() if f["job_id"] == job["id"]]
    return {**job, "files": files, "client": CLIENTS[job["client_id"]]}


def job_view(job: dict) -> dict:
    """The shape the screens use for one job."""
    from services.orchestrator import real_steps   # here, not at the top: real_steps loads the step code
    from services.orchestrator.main import engine_built
    built = engine_built()
    return {
        "id": job["id"],
        "code": job["code"],
        "client_id": job["client_id"],
        "problem": job["problem"],
        "status": job["status"],
        "status_note": job.get("status_note"),
        "checked_files": real_steps.checked_files(job),
        "files": [{**f, "read": False} for f in FILES.values() if f["job_id"] == job["id"]],
        "files_note": FILES_NOTE,
        "steps": [{"step": s.no, "name": s.name, "stage": s.stage, "status": job["steps"][s.no], "real": s.real,
                   "engine": str(s.no) in built,
                   "note": job.get("notes", {}).get(s.no) or _unbuilt_note(s, job["steps"][s.no])} for s in STEPS],
    }


NOT_REACHED = "Not built yet. Not reached: a step before it has not passed."


def _unbuilt_note(step, status: str) -> str:
    """A placeholder that ran was skipped and says so; one the job never reached must not claim it was skipped."""
    if step.real:
        return ""
    return PLACEHOLDER if status == "skipped" else NOT_REACHED


# ---- Fake numbers for the dashboard (figure objects, schemas/figure.v1.json) ----

_YEARS = ["FY2021", "FY2022", "FY2023"]
_REVENUE = {"FY2021": Decimal("2450000.00"), "FY2022": Decimal("2610000.00"), "FY2023": Decimal("2380000.00")}
_EXPENSES = {"FY2021": Decimal("2205000.00"), "FY2022": Decimal("2427300.00"), "FY2023": Decimal("2308600.00")}


def _money_figure(metric: str, period: str, amount: Decimal) -> dict:
    return {
        "id": metric, "period": period, "amount": str(amount), "currency": "USD",
        "display": fmt(amount, "money", currency="USD"),
        "displayShort": fmt(amount, "money_short", currency="USD"),
        "tag": "V", "status": "verified", "prov": f"pv_mock_{metric}_{period}",
    }


def figures(job_id: str) -> list[dict]:
    out = []
    for year in _YEARS:
        out.append(_money_figure("revenue_invoiced", year, _REVENUE[year]))
        out.append(_money_figure("operating_expenses", year, _EXPENSES[year]))
        margin = ((_REVENUE[year] - _EXPENSES[year]) / _REVENUE[year]).quantize(Decimal("0.0000000001"))
        out.append({
            "id": "operating_margin", "period": year, "amount": str(margin), "currency": None,
            "display": fmt(margin, "pct", precision=1, sign=True),
            "displayShort": fmt(margin, "pct", precision=1, sign=True),
            "tag": "D", "status": "derived", "prov": f"pv_mock_operating_margin_{year}",
        })
    return out


# ---- Fake reader output (schemas/extraction.v1.json) ----

def extraction(job_id: str, file_id: str) -> dict:
    f = FILES[file_id]
    return {
        "schema": "pg.extraction.v1",
        "job_id": job_id, "file_id": file_id, "file_sha256": "mock", "doc": f["name"],
        "status": "extracted", "doc_type": "bank_statement",
        "currency": "USD", "minor_per_major": 100, "scale_printed": "units",
        "locale_used": {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"},
        "reader": {"role": "A", "route": "text_layer", "engine": "mock", "engine_version": "0.0.0",
                   "recipe": None, "session_ref": None, "model_self_report": None},
        "records": [
            {"record_id": "R-0001", "seq": 1,
             "locator": {"kind": "pdf", "page": 1, "line": 12, "bbox": ["72.0", "410.0", "540.0", "422.0"]},
             "printed": {"date": "12/04/2023", "amount": "-1,250.00", "balance": "18,750.00"},
             "date": "2023-12-04", "description": "Payment to supplier (mock)", "amount": "-1250.00", "balance": "18750.00",
             "flags": []},
            {"record_id": "R-0002", "seq": 2,
             "locator": {"kind": "pdf", "page": 1, "line": 13, "bbox": ["72.0", "424.0", "540.0", "436.0"]},
             "printed": {"date": "12/11/2023", "amount": "4,300.00", "balance": "23,050.00"},
             "date": "2023-12-11", "description": "Customer deposit (mock)", "amount": "4300.00", "balance": "23050.00",
             "flags": []},
        ],
        "controls": {"opening_balance": "20000.00", "closing_balance": "23050.00"},
        "coverage": {"tables_found": 1, "tables_assigned": 1, "money_tokens": 6, "money_tokens_assigned": 6, "skipped": []},
        "flags": [],
    }
