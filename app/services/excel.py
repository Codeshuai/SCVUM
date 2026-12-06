"""Create a compact, styled XLSX report with only Python standard-library OOXML."""
import io
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET


MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'


def _column(index):
    value = ''
    while index:
        index, remainder = divmod(index - 1, 26)
        value = chr(65 + remainder) + value
    return value


def _xml(element):
    return ET.tostring(element, encoding='utf-8', xml_declaration=True)


def build_xlsx(headers, rows, sheet_name='检测结果'):
    ET.register_namespace('', MAIN)
    ET.register_namespace('r', REL)
    worksheet = ET.Element(f'{{{MAIN}}}worksheet')
    ET.SubElement(worksheet, f'{{{MAIN}}}sheetViews')
    view = worksheet.find(f'{{{MAIN}}}sheetViews')
    sheet_view = ET.SubElement(view, f'{{{MAIN}}}sheetView', {'workbookViewId': '0', 'showGridLines': '0'})
    ET.SubElement(sheet_view, f'{{{MAIN}}}pane', {'ySplit': '1', 'topLeftCell': 'A2',
                                                  'activePane': 'bottomLeft', 'state': 'frozen'})
    widths = [22, 34, 12, 10, 10, 15, 28, 42, 24, 14, 14, 14, 14, 54]
    cols = ET.SubElement(worksheet, f'{{{MAIN}}}cols')
    for index, width in enumerate(widths[:len(headers)], 1):
        ET.SubElement(cols, f'{{{MAIN}}}col', {'min': str(index), 'max': str(index),
                                               'width': str(width), 'customWidth': '1'})
    sheet_data = ET.SubElement(worksheet, f'{{{MAIN}}}sheetData')
    values = [headers] + rows
    for row_index, values_row in enumerate(values, 1):
        row = ET.SubElement(sheet_data, f'{{{MAIN}}}row', {
            'r': str(row_index), 'ht': '28' if row_index == 1 else '36', 'customHeight': '1'})
        for column_index, value in enumerate(values_row, 1):
            cell_ref = f'{_column(column_index)}{row_index}'
            style = '1' if row_index == 1 else ('3' if row_index % 2 else '2')
            if isinstance(value, bool):
                cell = ET.SubElement(row, f'{{{MAIN}}}c', {'r': cell_ref, 's': style, 't': 'b'})
                ET.SubElement(cell, f'{{{MAIN}}}v').text = '1' if value else '0'
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                cell = ET.SubElement(row, f'{{{MAIN}}}c', {'r': cell_ref, 's': style})
                ET.SubElement(cell, f'{{{MAIN}}}v').text = str(value)
            else:
                cell = ET.SubElement(row, f'{{{MAIN}}}c', {'r': cell_ref, 's': style, 't': 'inlineStr'})
                inline = ET.SubElement(cell, f'{{{MAIN}}}is')
                text = ET.SubElement(inline, f'{{{MAIN}}}t')
                text.text = '' if value is None else str(value)
    last = f'{_column(len(headers))}{max(1, len(values))}'
    ET.SubElement(worksheet, f'{{{MAIN}}}autoFilter', {'ref': f'A1:{last}'})

    workbook = ET.Element(f'{{{MAIN}}}workbook')
    sheets = ET.SubElement(workbook, f'{{{MAIN}}}sheets')
    ET.SubElement(sheets, f'{{{MAIN}}}sheet', {'name': sheet_name, 'sheetId': '1',
                                               f'{{{REL}}}id': 'rId1'})
    styles = _styles()
    timestamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    files = {
        '[Content_Types].xml': _content_types(),
        '_rels/.rels': _root_rels(),
        'docProps/app.xml': _app_props(sheet_name),
        'docProps/core.xml': _core_props(timestamp),
        'xl/workbook.xml': _xml(workbook),
        'xl/_rels/workbook.xml.rels': _workbook_rels(),
        'xl/styles.xml': styles,
        'xl/worksheets/sheet1.xml': _xml(worksheet),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def _styles():
    return b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="10"/><name val="Microsoft YaHei"/><color rgb="FF526273"/></font><font><b/><sz val="10"/><name val="Microsoft YaHei"/><color rgb="FFFFFFFF"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF147D70"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFF3F8F6"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border/><border><bottom style="thin"><color rgb="FFDDE7E3"/></bottom></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''


def _content_types():
    return b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>'''


def _root_rels():
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>'''.encode()


def _workbook_rels():
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'''.encode()


def _app_props(sheet_name):
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>ApiPilot</Application><TitlesOfParts><vt:vector size="1" baseType="lpstr"><vt:lpstr>{sheet_name}</vt:lpstr></vt:vector></TitlesOfParts></Properties>'''.encode('utf-8')


def _core_props(timestamp):
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:creator>ApiPilot</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">{timestamp}</dcterms:created></cp:coreProperties>'''.encode()
