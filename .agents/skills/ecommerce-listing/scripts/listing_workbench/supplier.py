import csv
import io
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from .embedded import read_embedded

IMAGE_TYPES = {'.jpg', '.jpeg', '.png', '.webp'}
TABLE_TYPES = {'.csv', '.tsv', '.xlsx'}

KEYS = {
    'id': ('product id', '商品 id', '商品编号', '商品id', '产品id', 'source_asin', 'asin', 'id', '商品编码'),
    'name': ('product name', 'product_name', '商品名称', '产品名称', '名称', 'item name', 'title', 'name'),
    'brand': ('brand', 'brandname', '品牌'),
    'sku': ('sku', 'seller sku', '商家sku', '货号', '产品sku'),
    'gtin': ('gtin','upc','ean','isbn','barcode','条码'),
    'quantity': ('quantity','available quantity','stock quantity','inventory','库存','库存数量'),
    'shipping': ('shipping profile','shipping template','warehouse','fulfillment','物流模板'),
    'compliance': ('compliance documents','product certificates','certifications','资质材料'),
    'eligibility': ('etsy eligibility','creativity standard','etsy eligibility confirmed'),
    'color': ('color', 'color / pattern', '颜色', '颜色/花色'),
    'size': ('size', '尺码', '规格选项'),
    'price': ('retail price usd', 'retail_price_usd', 'usd retail price', 'price_usd',
              '建议零售价usd', '美元零售价', '零售价usd', '零售价（usd）'),
    'condition': ('condition', '成色', '商品状态'),
    'photos': ('main image path', 'main_image_path', '主图路径', 'all image paths', 'image_paths',
               '全部图片路径', 'image url', 'image urls', '图片url', '图片链接', '图片路径', 'image'),
}

def key_name(value):
    return ' '.join(str(value).lower().strip().strip('\ufeff').split())

def lookup(row, key):
    for column in KEYS[key]:
        if row.get(column) not in (None, ''):
            return str(row[column]).strip()
    return ''

def read_tables(path):
    if path.suffix.lower() == '.xlsx':
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ValueError('读取 XLSX 需要 openpyxl。请用 start-listing-workbench 启动，或安装 requirements.txt。') from exc
        book = load_workbook(path, data_only=True, read_only=True, keep_links=False)
        try:
            return [(sheet.title, list(sheet.values)) for sheet in book.worksheets]
        finally:
            book.close()
    data = path.read_bytes()
    try:
        content = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        content = data.decode('gb18030')
    delimiter = '\t' if path.suffix.lower() == '.tsv' else ','
    return [(path.stem, list(csv.reader(io.StringIO(content, newline=''), delimiter=delimiter)))]

def rows_with_sources(path):
    for sheet, rows in read_tables(path):
        for offset, cells in enumerate(rows[:24]):
            headers = [key_name(c) if c is not None else '' for c in cells]
            if set(headers).intersection(KEYS['name']) or (set(headers).intersection(KEYS['id']) and set(headers).intersection(KEYS['sku'])):
                if len({h for h in headers if h}) != sum(bool(h) for h in headers):
                    raise ValueError(f'{sheet} 第 {offset + 1} 行存在重复列名。')
                for index, values in enumerate(rows[offset+1:], offset+2):
                    row = {col:str(v) for col,v in zip(headers,values) if col and v is not None and str(v).strip()}
                    if row:
                        yield row, {'file':path.name,'sheet':sheet,'row':index}
                break

def parse_price(raw):
    if not raw:
        return None
    value = re.sub(r'^(?:USD\s*|\$)', '', raw, flags=re.I).replace(',', '').strip()
    try:
        parsed = Decimal(value)
        if parsed.is_finite() and 0 <= parsed <= 100_000_000 and parsed == parsed.quantize(Decimal('.01')):
            return f'{parsed:.2f}'
    except InvalidOperation:
        pass
    return None

def verified_prices(row):
    prices={}
    for field,value in row.items():
        match=re.fullmatch(r'(?:retail price|retail_price|price)[ _]([a-z]{3})',field)
        if match and (parsed:=parse_price(value)) is not None:
            prices[match[1].upper()]=parsed
    if (usd:=parse_price(lookup(row,'price'))) is not None:
        prices['USD']=usd
    return prices

def https_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme=='https' and bool(url.hostname) and not (url.username or url.password)
                and not any(ch.isspace() or ord(ch)<32 for ch in value))
    except ValueError:
        return False

def inside(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False

def photo_paths(row, table, project, uploads, product_id):
    photos = []
    by_name = {p.name:p for p in uploads}
    for col in KEYS['photos']:
        raw = str(row.get(col, ''))
        try:
            values = json.loads(raw) if raw.startswith('[') else None
        except json.JSONDecodeError:
            values = None
        for value in values if isinstance(values,list) else re.split(r'[\n|]',raw):
            if not isinstance(value,str) or not value.strip():
                continue
            value = value.strip()
            if https_url(value):
                photos.append({'url':value,'kind':'original'})
                continue
            path = table.parent/Path(value)
            if path.suffix.lower() not in IMAGE_TYPES:
                continue
            if (inside(path,project) or inside(path,table.parent)) and path.is_file():
                photos.append({'path':str(path.resolve()),'kind':'original'})
            elif Path(value).name in by_name:
                photos.append({'path':str(by_name[Path(value).name]),'kind':'original'})
    if not photos:
        for path in uploads:
            if path.stem == product_id or path.stem.startswith((product_id+'-',product_id+'_')):
                photos.append({'path':str(path),'kind':'original'})
    return list({p.get('path',p.get('url')):p for p in photos}.values())[:12]

def read_products(table, project, uploads=(), count=None, *, image_dir=None, issues=None):
    products = {}
    variants = []
    findings = issues if issues is not None else []
    embedded = read_embedded(table,image_dir,findings) if table.suffix.lower()=='.xlsx' and image_dir else {}
    for row, provenance in rows_with_sources(table):
        name = lookup(row, 'name')
        pid = lookup(row, 'id') or lookup(row, 'sku')
        photos = embedded.pop((provenance['sheet'],provenance['row']),[])
        if not name:
            if pid and lookup(row,'sku'):
                variants.append((pid,row,provenance,photos))
            else:
                findings.append({**provenance,'reason':'缺少商品名称或可关联的变体 SKU。'})
            continue
        pid = pid or f'row-{provenance["sheet"]}-{provenance["row"]}'
        if pid in products:
            findings.append({**provenance,'reason':f'商品 ID 重复：{pid}。'})
            continue
        products[pid] = {
            'id':pid,'name':name,'brand':lookup(row,'brand'),'sku':lookup(row,'sku'),
            **{field:lookup(row,field) for field in ('gtin','quantity','shipping','compliance','eligibility','color','size')},
            'prices':verified_prices(row),
            'retail_usd':parse_price(lookup(row,'price')),'condition':lookup(row,'condition'),
            'fields':row,'source':provenance,'variants':[],
            'images':photos + photo_paths(row,table,project,uploads,pid),
        }
    if not products:
        raise ValueError('未找到商品。主表需要商品名称列，例如「商品名称」或 Product name。')
    seen = set()
    for pid,row,provenance,photos in variants:
        if pid not in products:
            findings.append({**provenance,'reason':f'变体找不到商品 ID：{pid}。'})
            continue
        sku = lookup(row,'sku')
        if (pid,sku) in seen:
            findings.append({**provenance,'reason':f'{pid} 的 SKU 重复：{sku}。'})
            continue
        seen.add((pid,sku))
        products[pid]['variants'].append({
            'sku':sku,'color':lookup(row,'color'),'size':lookup(row,'size'),
            'gtin':lookup(row,'gtin'),'quantity':lookup(row,'quantity'),
            'prices':verified_prices(row),
            'retail_usd':parse_price(lookup(row,'price')),'fields':row,'source':provenance,
        })
        products[pid]['images'].extend(photos)
    for sheet,row in embedded:
        findings.append({'file':table.name,'sheet':sheet,'row':row,'reason':'内嵌图无法关联到商品。'})
    if count is not None and (type(count) is not int or count<1):
        raise ValueError('商品数量必须为正整数。')
    return list(products.values())[:count],len(products)
