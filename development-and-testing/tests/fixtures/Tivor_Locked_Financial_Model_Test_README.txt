TIVOR LOCKED FINANCIAL MODEL — TEST FIXTURE

Files:
- Tivor_Locked_Financial_Model_Test.json: machine-readable model fixture for Task 1.
- Tivor_Locked_Financial_Model_Test.sha256: external SHA-256 manifest for integrity comparison.
- Tivor_Locked_Financial_Model_Test.xlsx: human-readable workbook with metadata, financial data, metric definitions and Task 1 negative test cases.

IMPORTANT:
1. All financial statement values are synthetic and are for software testing only.
2. The attached Bank_Book_36_Months.xlsx contains bank transactions, not a full income statement. Its bank inflows/outflows must not be silently treated as revenue/COGS or used to infer EBITDA/PAT.
3. Lock, validation and approval metadata are simulated. This is not a real company-approved or legally signed financial model.
4. The SHA-256 manifest detects file changes only when the implementation actually verifies the JSON bytes against the manifest. It does not make the file physically read-only or immutable.
5. Use the JSON fixture for the gate if the implementation accepts JSON. If your schema differs, adapt the fixture mapping without weakening gate rules.
6. Run positive and negative Task 1 tests. For end-to-end Tasks 1–3, independently check the expected metrics and comparisons.
