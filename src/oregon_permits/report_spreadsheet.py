"""Read tabular issue registers without executing workbook formulas or links."""

import csv
from datetime import date, timedelta
from io import BytesIO, StringIO
from pathlib import PurePosixPath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile


SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _xlsx_name(relationship):
    target = relationship.attrib["Target"]
    path = PurePosixPath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
    if relationship.attrib.get("TargetMode") == "External" or ".." in path.parts:
        raise ValueError("workbook sheet must be stored inside the XLSX file")
    return str(path)


def _xlsx_rows(content, sheet_name):
    with ZipFile(BytesIO(content)) as book:
        if sum(part.file_size for part in book.infolist()) > 64_000_000:
            raise ValueError("XLSX expanded size exceeds the review limit")
        workbook = ET.fromstring(book.read("xl/workbook.xml"))
        book_properties = workbook.find(SHEET + "workbookPr")
        epoch_1904 = book_properties is not None and book_properties.attrib.get("date1904", "").lower() in {"1", "true"}
        sheets = [sheet for sheet in workbook.findall(f"{SHEET}sheets/{SHEET}sheet") if sheet.get("name") == sheet_name]
        if len(sheets) != 1:
            raise ValueError("XLSX must have exactly one matching report sheet")
        relationships = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        worksheet = _xlsx_name(next(rel for rel in relationships if rel.get("Id") == sheets[0].attrib[REL + "id"]))
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            table = ET.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(part.text or "" for part in item.iter(SHEET + "t")) for item in table]
        grid = ET.fromstring(book.read(worksheet))
        for row in grid.findall(f"{SHEET}sheetData/{SHEET}row"):
            cells = {}
            for cell in row.findall(SHEET + "c"):
                reference = re.fullmatch(r"([A-Z]{1,3})[1-9]\d*", cell.get("r", ""))
                if not reference:
                    raise ValueError("invalid XLSX cell reference")
                column = 0
                for letter in reference[1]:
                    column = column * 26 + ord(letter) - 64
                if column > 512 or column in cells:
                    raise ValueError("invalid or excessively wide XLSX report")
                raw = cell.findtext(SHEET + "v") or ""
                kind = cell.get("t", "n")
                if cell.find(SHEET + "f") is not None or kind in {"e", "b"}:
                    value = None
                elif kind == "s":
                    value = strings[int(raw)]
                elif kind == "inlineStr":
                    value = "".join(part.text or "" for part in cell.iter(SHEET + "t"))
                elif raw and kind == "n":
                    value = float(raw)
                else:
                    value = raw
                cells[column] = value
            if cells:
                yield int(row.attrib["r"]), [cells.get(i, "") for i in range(1, max(cells) + 1)], epoch_1904


def report_sheet(content, layout, sheet_name):
    if layout == "csv":
        if sheet_name:
            raise ValueError("CSV reports have no sheet name")
        reader = csv.reader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        return ((reader.line_num, row, False) for row in reader)
    if layout == "xlsx" and sheet_name:
        return _xlsx_rows(content, sheet_name)
    raise ValueError("XLSX reports require an exact sheet name")


def excel_date(value, epoch_1904):
    if not value.is_integer() or not 1 <= value <= 2_958_000:
        raise ValueError("invalid Excel civil date")
    if not epoch_1904 and value <= 60:
        if value == 60:
            raise ValueError("Excel's February 29, 1900 is not a civil date")
        return date(1899, 12, 31) + timedelta(days=int(value))
    return (date(1904, 1, 1) if epoch_1904 else date(1899, 12, 30)) + timedelta(days=int(value))
