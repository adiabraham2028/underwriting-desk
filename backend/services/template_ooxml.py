from __future__ import annotations
from copy import deepcopy
from datetime import date, datetime
from io import BytesIO
from functools import cached_property
import math
import posixpath
import re
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as ET
from openpyxl.utils import coordinate_to_tuple, get_column_letter, range_boundaries
from openpyxl.utils.datetime import to_excel, MAC_EPOCH, WINDOWS_EPOCH

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
M = "{" + MAIN + "}"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RID = "{" + REL + "}id"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _xml(data):
    parser = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = ET.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("Workbook XML must not contain a DTD.")
    return root


def _related(source, target):
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), target)).lstrip("/")


class Template:

    def __init__(self, data):
        self.archive = ZipFile(BytesIO(data))
        self.parts = {}
        self.workbook = self.edit("xl/workbook.xml")
        self.sheets = self.workbook.find(M + "sheets")
        self.rels = _xml(self.archive.read("xl/_rels/workbook.xml.rels"))
        props = self.workbook.find(M + "workbookPr")
        self.epoch = (
            MAC_EPOCH
            if props is not None and props.get("date1904") in ("1", "true")
            else WINDOWS_EPOCH
        )
        self._date_style = None
        self.strings = []
        if "xl/sharedStrings.xml" in self.archive.namelist():
            self.strings = [
                "".join(s.itertext()) for s in _xml(self.archive.read("xl/sharedStrings.xml"))
            ]
        calc = self.workbook.find(M + "calcPr")
        if calc is not None:
            calc.attrib.update({"calcMode": "auto", "fullCalcOnLoad": "1", "forceFullCalc": "1"})
        self.paths = {
            node.get("Id"): _related("xl/workbook.xml", node.get("Target"))
            for node in self.rels
            if node.get("Type") == REL + "/worksheet"
        }

    def edit(self, path):
        if path not in self.parts:
            self.parts[path] = _xml(self.archive.read(path))
        return self.parts[path]

    def sheet(self, *names):

        def norm(text):
            return re.sub("[\\s_-]", "", text).casefold()

        for name in names:
            for sheet in self.sheets:
                if norm(sheet.get("name")) == norm(name):
                    return Grid(self, self.paths[sheet.get(RID)], sheet.get("name"))
        return None

    def lookup_rows(self, source_title):
        linked = set()
        pattern = re.compile(re.escape("'" + source_title + "'!") + "\\$?A\\$?(\\d+)\\b", re.I)
        for sheet in self.sheets:
            if sheet.get("name").strip().casefold() == "unit mix":
                path = self.paths[sheet.get(RID)]
                for formula in _xml(self.archive.read(path)).iter(M + "f"):
                    linked.update((int(number) for number in pattern.findall(formula.text or "")))
        return linked

    def add_sheet(self, name, widths, *, focus=False):
        index = 1 + max((int(node.get("sheetId")) for node in self.sheets))
        while f"xl/worksheets/sheet{index}.xml" in self.archive.namelist():
            index += 1
        path = f"xl/worksheets/sheet{index}.xml"
        key = f"rIdCharges{index}"
        while any((rel.get("Id") == key for rel in self.rels)):
            key += "_"
        if name.casefold() in {node.get("name").casefold() for node in self.sheets}:
            name = f"{name} {index}"
        descriptor = ET.SubElement(self.sheets, M + "sheet", name=name, sheetId=str(index))
        descriptor.set(RID, key)
        ET.SubElement(self.rels, self.rels[0].tag, Id=key, Type=REL + "/worksheet", Target=path[3:])
        self.parts["xl/_rels/workbook.xml.rels"] = self.rels
        types = self.edit("[Content_Types].xml")
        ET.SubElement(
            types,
            "{%s}Override" % ET.QName(types).namespace,
            PartName="/" + path,
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
        )
        root = ET.Element(M + "worksheet", nsmap={None: MAIN})
        ET.SubElement(root, M + "dimension", ref="A1")
        if focus:
            view = self.workbook.find(M + "bookViews/" + M + "workbookView")
            if view is not None:
                previous = int(view.get("activeTab", "0"))
                if 0 <= previous < len(self.sheets) - 1:
                    previous_path = self.paths.get(self.sheets[previous].get(RID))
                    if previous_path:
                        old = self.edit(previous_path)
                        for old_view in old.iter(M + "sheetView"):
                            old_view.attrib.pop("tabSelected", None)
                view.set("activeTab", str(len(self.sheets) - 1))
                views = ET.SubElement(root, M + "sheetViews")
                ET.SubElement(views, M + "sheetView", workbookViewId="0", tabSelected="1")
        columns = ET.SubElement(root, M + "cols")
        for i, width in enumerate(widths, 1):
            ET.SubElement(
                columns, M + "col", min=str(i), max=str(i), customWidth="1", width=str(width)
            )
        ET.SubElement(root, M + "sheetData")
        self.parts[path] = root
        return Grid(self, path, name)

    def rename_columns(self, table, labels):
        columns = list(table.find(M + "tableColumns"))[1:13]
        mapping = {
            col.get("name"): label
            for col, label in zip(columns, labels)
            if col.get("name") != label
        }
        if not mapping:
            return
        for column, label in zip(columns, labels):
            column.set("name", label)
        name = table.get("displayName")
        token = re.compile(
            "("
            + re.escape(name)
            + "(?:\\[\\[#Headers\\],|\\[\\[#Data\\],)?\\[)("
            + "|".join(map(re.escape, mapping))
            + ")\\]"
        )
        for path in self.paths.values():
            if path not in self.parts and name.encode() not in self.archive.read(path):
                continue
            for formula in self.edit(path).iter(M + "f"):
                original = formula.text or ""
                updated = token.sub(lambda m: m[1] + mapping[m[2]] + "]", original)
                if updated != original:
                    formula.text = updated
                    cell = formula.getparent()
                    value = cell.find(M + "v")
                    if value is not None and cell.get("t") == "str" and (value.text in mapping):
                        value.text = mapping[value.text]

    @cached_property
    def review_styles(self):
        styles = self.edit("xl/styles.xml")
        fonts = styles.find(M + "fonts")
        fills = styles.find(M + "fills")
        formats = styles.find(M + "cellXfs")
        result = {}
        for purpose, color, bg in [
            ("header", "FFFFFFFF", "FF14394B"),
            ("input", "FF115D58", "FFE1F4F0"),
            ("amount", "FF14394B", None),
        ]:
            font_id = str(len(fonts))
            font = ET.SubElement(fonts, M + "font")
            if purpose != "amount":
                ET.SubElement(font, M + "b")
            ET.SubElement(font, M + "color", rgb=color)
            ET.SubElement(font, M + "sz", val="11")
            ET.SubElement(font, M + "name", val="Calibri")
            fill_id = "0"
            if bg:
                fill_id = str(len(fills))
                pattern = ET.SubElement(
                    ET.SubElement(fills, M + "fill"), M + "patternFill", patternType="solid"
                )
                ET.SubElement(pattern, M + "fgColor", rgb=bg)
                ET.SubElement(pattern, M + "bgColor", indexed="64")
            result[purpose] = str(len(formats))
            style = ET.SubElement(
                formats,
                M + "xf",
                numFmtId="4" if purpose == "amount" else "0",
                fontId=font_id,
                fillId=fill_id,
                borderId="0",
                xfId="0",
                applyFont="1",
                applyFill="1",
                applyNumberFormat="1",
                applyAlignment="1",
            )
            ET.SubElement(style, M + "alignment", vertical="center")
        for collection in (fonts, fills, formats):
            collection.set("count", str(len(collection)))
        return result

    def date_style(self):
        if self._date_style is None:
            styles = self.edit("xl/styles.xml").find(M + "cellXfs")
            new_style = deepcopy(styles[0])
            new_style.set("numFmtId", "14")
            new_style.set("applyNumberFormat", "1")
            self._date_style = str(len(styles))
            styles.append(new_style)
            styles.set("count", str(len(styles)))
        return self._date_style

    def save(self):
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as target:
            for entry in self.archive.infolist():
                if entry.filename not in self.parts:
                    target.writestr(entry, self.archive.read(entry))
            for path, root in self.parts.items():
                target.writestr(
                    path, ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
                )
        self.archive.close()
        return output.getvalue()


class Grid:

    def __init__(self, book, path, title):
        self.book, self.path, self.title = (book, path, title)
        self.root = book.edit(path)
        self.data = self.root.find(M + "sheetData")
        self.rows = {int(row.get("r")): row for row in self.data.findall(M + "row")}
        self.cells = {coordinate_to_tuple(c.get("r")): c for c in self.data.iter(M + "c")}
        self.tables = {}
        rels = posixpath.join(posixpath.dirname(path), "_rels", posixpath.basename(path) + ".rels")
        if rels in book.archive.namelist():
            for node in _xml(book.archive.read(rels)):
                if node.get("Type") == REL + "/table":
                    table = book.edit(_related(path, node.get("Target")))
                    col, row, _, _ = range_boundaries(table.get("ref"))
                    self.tables[row, col] = table

    def value(self, row, col):
        cell = self.cells.get((row, col))
        if cell is None:
            return None
        formula = cell.find(M + "f")
        if formula is not None:
            return "=" + (formula.text or "")
        if cell.get("t") == "inlineStr":
            return "".join(cell.itertext())
        value = cell.findtext(M + "v")
        return self.book.strings[int(value)] if cell.get("t") == "s" and value else value

    def formula(self, row, col):
        cell = self.cells.get((row, col))
        return cell is not None and cell.find(M + "f") is not None

    def _new(self, row, col):
        if not 1 <= row <= 1048576:
            raise ValueError("The report exceeds the Excel row limit.")
        if row not in self.rows:
            record = ET.Element(M + "row", r=str(row))
            self.rows[row] = record
            if len(self.data) and int(self.data[-1].get("r")) > row:
                next((r for r in self.data if int(r.get("r")) > row)).addprevious(record)
            else:
                self.data.append(record)
        record = self.rows[row]
        cell = ET.Element(M + "c", r=get_column_letter(col) + str(row))
        self.cells[row, col] = cell
        for other in record:
            if other.tag != M + "c" or coordinate_to_tuple(other.get("r"))[1] > col:
                other.addprevious(cell)
                break
        else:
            record.append(cell)
        return cell

    def write(self, row, col, value):
        cell = self.cells.get((row, col))
        if cell is None:
            if value is None:
                return
            cell = self._new(row, col)
        if self.formula(row, col):
            raise ValueError(f"Template formula occupies an input at {self.title}!{cell.get('r')}.")
        for child in list(cell):
            if child.tag in (M + "is", M + "v"):
                cell.remove(child)
        cell.attrib.pop("t", None)
        if value is None:
            return
        if isinstance(value, (date, datetime)):
            if cell.get("s", "0") == "0":
                cell.set("s", self.book.date_style())
            value = to_excel(value, self.book.epoch)
        if isinstance(value, (int, float)) and (not isinstance(value, bool)):
            if not math.isfinite(value):
                raise ValueError("Non-finite numeric value in export.")
            ET.SubElement(cell, M + "v").text = str(value)
        else:
            value = str(value)
            if len(value) > 32767:
                raise ValueError("A line exceeds the Excel cell length limit.")
            cell.set("t", "inlineStr")
            text = ET.SubElement(ET.SubElement(cell, M + "is"), M + "t")
            text.set(XML_SPACE, "preserve")
            text.text = value

    def highlight(self, row, col, kind):
        cell = self.cells.get((row, col))
        if cell is None:
            cell = self._new(row, col)
        cell.set("s", self.book.review_styles[kind])
        self.rows[row].attrib.update(
            {"ht": "22" if kind == "header" else "18", "customHeight": "1"}
        )

    def choices(self, cells, source):
        group = ET.SubElement(self.root, M + "dataValidations", count="1")
        check = ET.SubElement(
            group,
            M + "dataValidation",
            type="list",
            allowBlank="1",
            showErrorMessage="1",
            errorTitle="Choose a listed code",
            error="Select a template code from the dropdown.",
            sqref=cells,
        )
        ET.SubElement(check, M + "formula1").text = source

    def link_code(self, row, column, review, index):
        cell = self.cells.get((row, column))
        if cell is None:
            cell = self._new(row, column)
        if self.formula(row, column):
            raise ValueError("The destination type already contains a formula.")
        cached = self.value(row, column)
        self.write(row, column, None)
        cell.set("t", "str")
        ref = "'" + review.title.replace("'", "''") + "'!$"
        choice, source = (f"{ref}D${index}", f"{ref}A${index}")
        ET.SubElement(cell, M + "f").text = f'IF({choice}="",{source},{choice})'
        ET.SubElement(cell, M + "v").text = cached or ""

    def set_dimensions(self):
        dimension = self.root.find(M + "dimension")
        if dimension is not None and self.cells:
            _, _, last_col, last_row = range_boundaries(dimension.get("ref"))
            col = max(last_col, max((col for _, col in self.cells)))
            row = max(last_row, max(self.rows))
            dimension.set("ref", f"A1:{get_column_letter(col)}{row}")

    def prepare(self, header, start, width, count):
        table = self.tables.get((header, start))
        end = header + count
        previous = header
        if table is not None:
            _, _, right, previous = range_boundaries(table.get("ref"))
            if right < start + width - 1 or table.get("totalsRowCount", "0") != "0":
                raise ValueError(f"Unsupported totals or table size on {self.title}.")
            if end > previous:
                if any(
                    (
                        self.value(r, c) is not None
                        for r, c in self.cells
                        if previous < r <= end and start <= c <= right
                    )
                ):
                    raise ValueError(
                        f"More input rows would overwrite existing content on {self.title}."
                    )
                for node in table.iter():
                    ref = node.get("ref")
                    if ref and ref.endswith(str(previous)):
                        node.set("ref", re.sub("\\d+$", str(end), ref))
                columns = list(table.find(M + "tableColumns"))
                for row in range(previous + 1, end + 1):
                    for col, column in enumerate(columns, start):
                        source = self.cells.get((previous, col))
                        if (row, col) not in self.cells:
                            self._new(row, col)
                        cell = self.cells[row, col]
                        if source is not None and source.get("s"):
                            cell.set("s", source.get("s"))
                        formula = column.findtext(M + "calculatedColumnFormula")
                        if formula:
                            if col < start + width or "[#This Row]" not in formula:
                                raise ValueError(
                                    f"Cannot extend calculated columns on {self.title}."
                                )
                            ET.SubElement(cell, M + "f").text = formula
        else:
            while self.value(previous + 1, start) is not None and (
                not self.formula(previous + 1, start)
            ):
                previous += 1
            if any(
                (
                    self.value(r, c) is not None
                    for r, c in self.cells
                    if previous < r <= end and start <= c < start + width
                )
            ):
                raise ValueError(f"New rows would overwrite existing content on {self.title}.")
        for row, col in list(self.cells):
            if (
                end < row <= previous
                and start <= col < start + width
                and (not self.formula(row, col))
            ):
                self.write(row, col, None)
        return table
