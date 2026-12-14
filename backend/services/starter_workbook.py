from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from services.seed_classifications import THE_21_CATEGORIES


def starter_bytes():
    book = Workbook()
    summary = book.active
    summary.title = "Summary"
    t12 = book.create_sheet("T12")
    rr = book.create_sheet("Rent Roll")

    def header(sheet, row, labels):
        for i, title in enumerate(labels, 1):
            cell = sheet.cell(row, i, title)
            cell.fill = PatternFill("solid", fgColor="14394B")
            cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[row].height = 24

    for sheet, title in [
        (summary, "Underwriting   /   Overview"),
        (t12, "Trailing 12 months"),
        (rr, "Rent roll   /   Charges"),
    ]:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.sheet_properties.tabColor = "137C74"
        sheet.sheet_view.zoomScale = 90
        for i in range(1, 16):
            sheet.column_dimensions[get_column_letter(i)].width = 18
        sheet.column_dimensions["A"].width = 39
        sheet["A1"] = title
        sheet["A1"].font = Font(name="Calibri", size=17, bold=True, color="115D58")
        sheet.row_dimensions[1].height = 35
    summary.column_dimensions["B"].width = 34
    summary["A2"] = "Property"
    summary["A6"] = "Units in rent roll"
    summary["A4"] = "Review assignments before relying on totals."
    header(summary, 8, ["Assignment", "Trailing amount"])
    for i, label in enumerate(THE_21_CATEGORIES, 9):
        summary.cell(i, 1, label)
        amount = summary.cell(i, 2, f"=SUMIF(T12!O:O,A{i},T12!N:N)")
        amount.number_format = '#,##0.00;[Red](#,##0.00);"-"'
    summary["A31"], summary["B31"] = (
        "Assignment check (should be zero)",
        "=ROUND(SUM(T12!N:N)-SUM(B9:B29),2)",
    )
    summary["B31"].number_format = "#,##0.00"
    summary.freeze_panes = "B9"
    t12["A3"] = "Amounts retain the source statement's sign."
    t12["A15"] = "Statement period"
    header(
        t12,
        16,
        ["CATEGORY", None]
        + [f'=IF($B16="","",EDATE($B16,{i}))' for i in range(1, 12)]
        + ["Total", "Assignment"],
    )
    for col in range(2, 14):
        t12.cell(16, col).number_format = "mmm yy"
    t12.freeze_panes = "B17"
    rr["A2"] = "As of"
    rr["A3"].number_format = "mmm d, yyyy"
    header(
        rr,
        30,
        [
            "Unit",
            "Type",
            "Area (sf)",
            "Status",
            "Resident ID",
            "Market rent",
            "Charge",
            "Amount",
            "",
            "",
            "Move in",
            "Lease end",
        ],
    )
    rr.freeze_panes = "B31"
    for i in range(5, 30):
        rr.row_dimensions[i].hidden = True
    for i in range(5, 14):
        t12.row_dimensions[i].hidden = True
    out = BytesIO()
    book.save(out)
    return out.getvalue()
