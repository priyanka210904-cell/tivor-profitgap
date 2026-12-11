"""Makes demo_checking_statement_jan2024.pdf: the demo CSV printed as a one-page statement (synthetic data).
Needs reportlab (only for this script):  python make_demo_pdf.py demo_checking_statement_jan2024.pdf
"""
import sys
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
out = sys.argv[1]
c = canvas.Canvas(out, pagesize=letter)
c.setTitle("Demo Community Bank - Business Checking (SYNTHETIC SAMPLE)")
y = 740
c.setFont("Helvetica-Bold", 13); c.drawString(50, y, "Demo Community Bank - Business Checking (SYNTHETIC SAMPLE)")
y -= 18; c.setFont("Helvetica", 10); c.drawString(50, y, "Account holder: Demo Supplies Inc. (synthetic)")
y -= 14; c.drawString(50, y, "Statement period: January 1, 2024 through January 31, 2024")
rows = [
 ("01/02/2024", "Opening Balance", "", "", "20,000.00"),
 ("01/04/2024", "Payment to Harbor Paper Co.", "1,250.00", "", "18,750.00"),
 ("01/08/2024", "Card purchase - Office Depot", "84.19", "", "18,665.81"),
 ("01/11/2024", "Customer deposit - Bayside Cafe", "", "4,300.00", "22,965.81"),
 ("01/15/2024", "(as per details)", "", "", ""),
 ("01/18/2024", "Payroll transfer", "6,420.50", "", "16,545.31"),
 ("01/24/2024", "Customer deposit - Fore Street Market", "", "2,915.75", "19,461.06"),
 ("01/29/2024", "Monthly service fee", "15.00", "", "19,446.06"),
 ("", "Total", "7,769.69", "7,215.75", ""),
 ("01/31/2024", "Closing Balance", "", "", "19,446.06"),
]
y -= 34; c.setFont("Helvetica-Bold", 10)
c.drawString(50, y, "Date"); c.drawString(130, y, "Description")
c.drawRightString(420, y, "Withdrawal"); c.drawRightString(495, y, "Deposit"); c.drawRightString(570, y, "Balance")
c.line(50, y - 4, 570, y - 4)
c.setFont("Helvetica", 10)
for d, desc, out_, in_, bal in rows:
    y -= 18
    if desc == "Total":
        c.line(340, y + 12, 570, y + 12); c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, d); c.drawString(130, y, desc)
    c.drawRightString(420, y, out_); c.drawRightString(495, y, in_); c.drawRightString(570, y, bal)
    c.setFont("Helvetica", 10)
c.showPage(); c.save()
