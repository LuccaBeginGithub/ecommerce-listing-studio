"""Fill tenant-supplied import layouts with explicitly verified bindings."""

import csv
import io
from decimal import Decimal, InvalidOperation

from .exports import as_html, csv_cell
from .supplier import key_name


def fill(content, filename, config, items, platform, target, entries):
    row_offset=config.get('header_row',1)
    columns=config.get('columns')
    mandatory=config.get('required')
    if type(row_offset) is not int or not 1<=row_offset<=100 or not isinstance(columns,dict) or not columns or not isinstance(mandatory,list) or not mandatory:
        raise ValueError('请提供模板表头行号、字段映射和必填字段。')
    if config.get('verified_context')!={k:target[k] for k in ('platform','site','mode')}:
        raise ValueError('请确认模板的站点和卖家模式与当前批次一致。')
    if not config.get('category_ids') or any(i['drafts'][platform]['category_id'] not in config['category_ids'] for i in items):
        raise ValueError('模板的适用类目尚未验证。')
    if any(i['source']['variants'] for i in items) and not config.get('variant_layout_verified'):
        raise ValueError('模板的变体和父子 SKU 布局尚未验证。')
    records=[record for item in items for record in entries(item,platform,target)]
    if filename.lower().endswith('.xlsx'):
        import openpyxl
        book=openpyxl.load_workbook(io.BytesIO(content))
        sheet=book[config['sheet']] if config.get('sheet') else book.active
        headers=[cell.value for cell in sheet[row_offset]]
        start=config.get('first_data_row',row_offset+1)
        if type(start) is not int or not row_offset<start<=200:
            raise ValueError('模板的数据起始行无效。')
        if any(cell.value not in (None,'') for row in sheet.iter_rows(min_row=start) for cell in row):
            raise ValueError('请使用数据区为空的模板，或指定说明行之后的数据起始行。')
        data=bind(headers,columns,mandatory,records)
        for row_index,row in enumerate(data,start):
            for col_index,value in enumerate(row,1):
                if value=='':
                    continue
                cell=sheet.cell(row_index,col_index,value)
                if cell.data_type=='f':
                    cell.data_type='s'
        output=io.BytesIO()
        book.save(output)
        return output.getvalue()
    if not filename.lower().endswith('.csv'):
        raise ValueError('卖家模板须为 CSV 或 XLSX。')
    rows=list(csv.reader(io.StringIO(content.decode('utf-8-sig'))))
    start=config.get('first_data_row',row_offset+1)
    if type(start) is not int or not row_offset<start<=200 or row_offset>len(rows) or any(any(r) for r in rows[start-1:]):
        raise ValueError('CSV 需要保留表头，数据区须为空。')
    data=bind(rows[row_offset-1],columns,mandatory,records)
    dest=io.StringIO(newline='')
    writer=csv.writer(dest,lineterminator='\n')
    writer.writerows(rows[:start-1])
    writer.writerows([[csv_cell(v) if isinstance(v,str) else v for v in row] for row in data])
    return dest.getvalue().encode('utf-8-sig')


def bind(headers, columns, mandatory, records):
    if any(not isinstance(col,str) or headers.count(col)!=1 for col in columns):
        raise ValueError('模板列名缺失或重复，无法安全填充。')
    if any(not isinstance(col,str) or col not in columns for col in mandatory):
        raise ValueError('每列必填字段都需要已确认的映射。')
    data=[]
    for record in records:
        values={}
        for column,binding in columns.items():
            if isinstance(binding,dict) and set(binding)=={'constant'} and isinstance(binding['constant'],str):
                values[column]=binding['constant']
            elif isinstance(binding,dict) and set(binding)=={'field','type'}:
                source=binding['field']
                if not isinstance(source,str) or source not in record:
                    raise ValueError(f'模板列 {column} 的来源无效。')
                values[column]=typed_cell(record[source],binding['type'],column)
            elif isinstance(binding,str) and binding in record:
                values[column]=record[binding]
            else:
                raise ValueError(f'模板列 {column} 的来源无效。')
        blank=[c for c in mandatory if values[c] in ('',None)]
        if blank:
            raise ValueError(f"SKU {record['SKU']} 的必填字段为空：{', '.join(blank)}")
        data.append([values.get(h,'') for h in headers])
    return data


def typed_cell(value,kind,column):
    if kind not in ('integer','decimal'):
        raise ValueError(f'模板列 {column} 仅支持指定 integer 或 decimal 数值类型。')
    if value in ('',None):
        return ''
    try:
        number=Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f'模板列 {column} 的值不是数字。') from exc
    if not number.is_finite() or abs(number)>10**15 or (kind=='integer' and number!=number.to_integral_value()):
        raise ValueError(f'模板列 {column} 的数字不符合指定类型。')
    return int(number) if kind=='integer' else number


def translations(content, items, bindings, locale):
    reader=csv.DictReader(io.StringIO(content.decode('utf-8-sig')))
    required={'type','identification','field','locale','translated content'}
    headers=reader.fieldnames or []
    names={key_name(h):h for h in headers}
    if not required.issubset(names) or len(headers)!=len(names):
        raise ValueError('Shopify 翻译模板缺少可识别的资源 ID、字段或语言列。')
    resource_ids=bindings.get('resource_ids',{})
    store_locale=bindings.get('store_locale',locale)
    market=bindings.get('market')
    if not isinstance(resource_ids,dict) or not isinstance(store_locale,str) or (market is not None and not isinstance(market,str)):
        raise ValueError('翻译模板需要有效的资源 ID 对照、语言和可选市场。')
    by_id={str(resource_ids[item['source']['id']]):item for item in items if item['source']['id'] in resource_ids}
    if not by_id or len(by_id)!=len(resource_ids):
        raise ValueError('请提供唯一且属于本批次的商品 ID 与 Shopify 资源 ID 对照。')
    values={'title':'title','meta_title':'seo_title','meta_description':'seo_description','body_html':'description'}
    output=io.StringIO(newline='')
    writer=csv.DictWriter(output,headers,lineterminator='\n')
    writer.writeheader()
    written=set()
    for row in reader:
        field=row[names['field']]
        resource=row[names['identification']]
        language=row[names['locale']]
        resource_type=row.get(names['type']) or ''
        if (resource not in by_id or field not in values or resource_type.casefold() not in ('product','products')
                or (language or '').casefold()!=store_locale.casefold()):
            continue
        if market is not None and row.get(names.get('market'),'')!=market:
            continue
        if (resource,field) in written:
            raise ValueError('翻译模板包含相同资源及语言的重复字段，请先明确目标市场。')
        draft=by_id[resource]['drafts']['shopify']
        row[names['translated content']]=csv_cell(as_html(draft) if field=='body_html' else draft[values[field]])
        writer.writerow(row)
        written.add((resource,field))
    if {resource for resource,field in written if field=='title'}!=set(by_id):
        raise ValueError('模板中找不到每个对应资源的产品标题及目标语言。')
    return output.getvalue().encode('utf-8')
