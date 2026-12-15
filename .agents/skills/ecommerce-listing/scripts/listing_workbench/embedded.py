"""Read ordinary Excel drawing pictures without changing the source workbook."""
from collections import defaultdict
from hashlib import sha256
import posixpath
from xml.etree import ElementTree as ET
from zipfile import ZipFile


REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
MAX_IMAGE = 16 * 1024 * 1024
MAX_XML = 12 * 1024 * 1024


def xml_part(book, name):
    try:
        info = book.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML:
        raise ValueError(f'Excel 部件过大：{name}')
    return ET.fromstring(book.read(info))


def relationships(book, part):
    folder, name = posixpath.split(part)
    root = xml_part(book, posixpath.join(folder, '_rels', name + '.rels'))
    return {
        child.attrib['Id']: posixpath.normpath(posixpath.join(folder, child.attrib['Target'])).lstrip('/')
        for child in (list(root) if root is not None else [])
        if child.get('TargetMode') != 'External'
    }


def format_hint(data):
    if data.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    return ''


def read_embedded(table, output, issues):
    images = defaultdict(list)
    with ZipFile(table) as book:
        workbook = 'xl/workbook.xml'
        sheet_paths = relationships(book, workbook)
        root = xml_part(book, workbook)
        if root is None:
            return images
        for sheet in root.findall('.//{*}sheet'):
            name = sheet.get('name')
            sheet_path = sheet_paths.get(sheet.get(REL + 'id'))
            if not sheet_path or not sheet_path.startswith('xl/worksheets/'):
                continue
            worksheet = xml_part(book, sheet_path)
            if worksheet is None:
                continue
            drawings = relationships(book, sheet_path)
            for link in worksheet.findall('{*}drawing'):
                part = drawings.get(link.get(REL + 'id'))
                if not part or not part.startswith('xl/drawings/'):
                    continue
                drawing = xml_part(book, part)
                if drawing is None:
                    continue
                assets = relationships(book, part)
                anchors = []
                for anchor in drawing:
                    pic = anchor.find('{*}pic')
                    if pic is None:
                        continue
                    start = anchor.find('{*}from')
                    blip = pic.find('.//{*}blip')
                    if start is None or blip is None:
                        issues.append({'sheet':name,'row':None,'reason':'图片没有可识别的商品行。'})
                        continue
                    try:
                        row = int(start.findtext('{*}row', default='-1')) + 1
                        col = int(start.findtext('{*}col', default='-1'))
                    except ValueError:
                        row, col = 0, -1
                    path = assets.get(blip.get(REL + 'embed'))
                    if row < 1 or col < 0 or not path or not path.startswith('xl/media/') or path not in book.namelist():
                        issues.append({'sheet':name,'row':row or None,'reason':'图片锚点或嵌入文件无效。'})
                        continue
                    anchors.append((row,col,path))
                for row,col,path in sorted(anchors):
                    info = book.getinfo(path)
                    if info.file_size > MAX_IMAGE:
                        issues.append({'sheet':name,'row':row,'reason':'内嵌图片超过 16 MiB。'})
                        continue
                    data = book.read(info)
                    suffix = format_hint(data)
                    if not suffix:
                        issues.append({'sheet':name,'row':row,'reason':'内嵌图片格式不受支持。'})
                        continue
                    digest = sha256(data).hexdigest()
                    output.mkdir(parents=True, exist_ok=True)
                    dest = output / (digest + suffix)
                    if not dest.exists():
                        dest.write_bytes(data)
                    images[(name,row)].append({'path':str(dest),'kind':'original','sha256':digest,
                                               'source_cell':{'sheet':name,'row':row,'column':col+1}})
    return images
