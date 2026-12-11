import json, os, sys, pymupdf, shutil
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/scanned_statement_apr2024.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scanned_statement_apr2024.pdf.json")
d = pymupdf.open(SRC)
flags = []
text_chars = sum(len(p.get_text().strip()) for p in d)
imgs = sum(len(p.get_images()) for p in d)
ocr = shutil.which("tesseract") is not None
out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "bank_statement",
       "records": [], "controls": {}, "flags": flags}
if text_chars == 0:
    out["status"] = "cannot_extract"
    flags.append({"code": "no_text_layer",
        "detail": f"{d.page_count} page(s), {text_chars} text characters, {imgs} embedded image(s) "
                  f"(producer: {d.metadata.get('producer')}); page is a scanned JPEG with no text layer, no fonts, no annotations. "
                  f"No OCR engine available (tesseract present: {ocr}). Amounts cannot be read by code, so none are output."})
    flags.append({"code": "doc_type_from_visual_inspection",
        "detail": "Rendered page 1 shows a Business Checking bank statement for April 2024 (account summary, transaction history with deposits/withdrawals/ending daily balance); doc_type set from that visual inspection only."})
    flags.append({"code": "incomplete_document",
        "detail": f"Page header reads 'Page 1 of 5' but the file contains only {d.page_count} page; even with OCR the transaction history would be truncated (last visible date 4/5)."})
json.dump(out, open(OUT, "w"), indent=2)
print(json.dumps(out, indent=2))
