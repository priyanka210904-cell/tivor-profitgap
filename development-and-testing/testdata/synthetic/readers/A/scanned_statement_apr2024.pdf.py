#!/usr/bin/env python3
"""Recipe for scanned_statement_apr2024.pdf.
Detects whether the PDF has a usable text layer. If not (image-only scan) it emits
status cannot_extract: no OCR engine is available in this environment and numbers
may not be typed by hand."""
import json, os, sys
import pymupdf, pdfplumber

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/scanned_statement_apr2024.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scanned_statement_apr2024.pdf.json")

def main(out=OUT):
    doc = pymupdf.open(SRC)
    pages = []
    for i, p in enumerate(doc):
        imgs = p.get_images(full=True)
        pages.append({"page": i + 1, "text_chars": len(p.get_text().strip()),
                      "images": [(im[2], im[3], im[5] if len(im) > 5 else None, im[8] if len(im) > 8 else None) for im in imgs]})
    with pdfplumber.open(SRC) as pdf:
        plumber_chars = sum(len(pg.chars) for pg in pdf.pages)
    total_text = sum(p["text_chars"] for p in pages)
    meta = doc.metadata or {}
    flags = []
    if total_text == 0 and plumber_chars == 0:
        img_desc = "; ".join(f"page {p['page']}: {len(p['images'])} image(s) {p['images']}" for p in pages)
        flags.append({"code": "no_text_layer",
                      "detail": f"PDF has {doc.page_count} page(s), 0 extractable text characters (pymupdf and pdfplumber). "
                                f"Content is a raster scan only ({img_desc}; producer '{meta.get('producer','')}'). "
                                "No OCR engine is available and hand-typing values is not permitted, so no records/controls were produced."})
        flags.append({"code": "doc_type_from_visual_inspection",
                      "detail": "Rendered page 1 visually shows a business checking account statement (account summary, transaction history with "
                                "Deposits/Credits, Withdrawals/Debits and Ending daily balance columns), so doc_type is bank_statement. "
                                "No values were taken from the image."})
        flags.append({"code": "incomplete_document",
                      "detail": f"The scanned page header reads 'Page 1 of 5' (visual inspection), but the file contains only {doc.page_count} page(s); "
                                "pages 2-5, including the rest of the transaction history and any closing summary, are missing. "
                                "Even OCR of this file would not give the full April 2024 transaction list."})
        result = {"doc": os.path.basename(SRC), "status": "cannot_extract", "doc_type": "bank_statement",
                  "records": [], "controls": {}, "flags": flags}
    else:
        raise SystemExit("Text layer present: this recipe expects an image-only scan; re-inspect the file.")
    with open(out, "w") as f:
        json.dump(result, f, indent=2)
    return result

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else OUT)
