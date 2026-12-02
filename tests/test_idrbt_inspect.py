"""IDRBT inspection utility: stdlib xlsx reading, label parsing, derivation rule and QA flags.
Uses a tiny generated workbook - the real dataset is not needed (and is git-ignored)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from eval.idrbt_inspect import build_labels, dhash, read_xlsx

_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def _sheet(rows: list[list[str]]) -> str:
    out = []
    for i, row in enumerate(rows, 1):
        cells = "".join(f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(row) if v != "")
        out.append(f'<row r="{i}">{cells}</row>')
    return f'<worksheet {_NS}><sheetData>{"".join(out)}</sheetData></worksheet>'


def _xlsx(path: Path, main: list[list[str]], pens: list[list[str]]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {_NS} {_R}><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/>'
                                      f'<sheet name="Sheet2" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", _sheet(main))
        z.writestr("xl/worksheets/sheet2.xml", _sheet(pens))
    return path


HEADER = ["CHEQUE NO ", "USER 1", "PEN1", "LETTERS WRIITEN 1", "USER 2", "PEN 2", "LETTERS WRITTEN 2", "BANK NAME"]
PENS = [["PEN ID", "PEN NAME ", "COLOR"], ["1", "A", "BLUE"], ["2", "B", "BLUE"], ["8", "C", "BLACK"]]


def test_read_xlsx_and_labels(tmp_path: Path) -> None:
    x = _xlsx(tmp_path / "d.xlsx", [
        HEADER,
        ["309135", "1", "1", "Anil verma,twenty five thousand,25000", "2", "2", "bhaskar,one lakh,1", "AXIS BANK"],
        ["83654", "8", "8", "m suresh rao,eight lakhs,800000", "3", "1", "kiran,eighty,8", "SYNDICATE BANK"],
        ["309133", "3", "1", "ONE LAKH,ONE LAKH,100000", "9", "2", "TESTNAME,ONE CRORE,1", "AXIS BANK"],
        ["309082", "1", "1", "x,thirty lacks,3000000", "2", "2", "only one part", "AXIS BANK"],
    ], PENS)
    sheets = read_xlsx(x)
    assert set(sheets) == {"Sheet1", "Sheet2"}
    labels, pens, notes = build_labels(sheets)
    by = {lb["cheque_no"]: lb for lb in labels}
    assert len(pens) == 3 and pens[0]["ink_colour"] == "blue"
    # leading zero restored (Excel turned 083654 into 83654) and mapped to the original file name
    assert by["083654"]["image_file"] == "Cheque 083654.tif"
    # writer 2 PREPENDS to both amount fields: "one lakh twenty five thousand" == 1,25,000
    a = by["309135"]
    assert a["derived_amount_paise"] == 125000 * 100 and a["derived_status"] == "consistent" and not a["flags"]
    assert by["083654"]["derived_amount_paise"] == 8800000 * 100
    # a scale insertion the simple rule cannot express is FLAGGED, never "fixed"
    c = by["309133"]
    assert c["derived_amount_paise"] is None and c["derived_status"] == "NEEDS_MANUAL_VERIFICATION" and "!=" in c["flags"]
    # malformed writer-2 cell is reported
    assert "expected 3" in by["309082"]["flags"]
    assert a["pen1_colour"] == "blue" and by["083654"]["pen1_colour"] == "black"
    assert "payee order is NOT derived" in notes["derivation_rule"]


def test_dhash_distinguishes_images() -> None:
    import numpy as np

    a = np.zeros((40, 80), np.uint8)
    a[:, 40:] = 255
    b = a.copy()[:, ::-1]
    assert dhash(a) == dhash(a.copy()) and dhash(a) != dhash(b)
