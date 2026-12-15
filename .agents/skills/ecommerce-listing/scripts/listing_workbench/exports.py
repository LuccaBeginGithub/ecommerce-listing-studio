import csv
import io
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from html import escape

from .catalog import PLATFORMS, currency_for
from .media import eligible, ordered
from .supplier import https_url, key_name, lookup

SHOPIFY_HEADERS = [
    'Title','URL handle','Description','Vendor','Product category','Tags','Published on online store',
    'Status','SKU','Option1 name','Option1 value','Option2 name','Option2 value','Price','Product image URL',
    'Image position','Image alt text','SEO title','SEO description',
]
EBAY_ALIASES = {
    'category id':'category','categoryid':'category','category':'category',
    'title':'title','item title':'title','description':'description','item description':'description',
    'condition id':'condition','conditionid':'condition',
    'price':'price','start price':'price','startprice':'price',
    'custom label (sku)':'sku','customlabel':'sku','sku':'sku',
    'picurl':'photos','item photo url':'photos','item photo urls':'photos','picture url':'photos',
    'quantity':'quantity',
}

def amount(value, rate='1'):
    if value is None:
        return ''
    return str((Decimal(value)*Decimal(rate)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))

def condition_code(condition):
    return {'new':'1000','全新':'1000','used':'3000','二手':'3000'}.get(condition.casefold(),'')

SELLER_FIELDS=('brand','color','size','sku','quantity','gtin','shipping','compliance','eligibility','condition')
VARIANT_FIELDS=('sku','quantity','gtin','color','size')


def effective_source(item):
    source=item['source']
    adjustments=item.get('overrides',{})
    edits=adjustments.get('seller',{})
    def merged(record, values):
        prices={**record.get('prices',{}),**values.get('prices',{})}
        return {**record,**values.get('fields',{}),'prices':prices,
                'retail_usd':prices.get('USD') or record.get('retail_usd')}
    main=merged({**source,'retail_usd':adjustments.get('retail_usd') or source.get('retail_usd'),
                 'condition':adjustments.get('condition') or source.get('condition','')},edits)
    if adjustments.get('retail_usd') and not edits.get('prices',{}).get('USD'):
        main['retail_usd']=adjustments['retail_usd']
    variants=edits.get('variants',{})
    main['variants']=[merged(v,variants.get(str(index),{})) for index,v in enumerate(source['variants'])]
    return main


def offered_images(item,platform='shopify'):
    links=item.get('overrides',{}).get('photo_urls',[])
    if links:
        return [{'url':url,'kind':'seller_confirmed'} for url in links]
    return [photo for photo in ordered(item) if eligible(photo,platform)]

def copy_checks(item, platform, target=None):
    key=platform
    source=effective_source(item)
    draft=item['drafts'].get(key)
    if not draft:
        return [{'level':'block','text':'尚无草稿。'}]
    issues=[]
    def add(text,level='block'):
        issues.append({'level':level,'text':text})
    if not draft['description'].strip():
        add('缺少商品描述。')
    if not draft['title'].strip():
        add('缺少商品标题。')
    category=draft['category_id']
    valid_id=bool(re.fullmatch(r'[a-z]+(?:-\d+)+',category)) if key=='shopify' else category.isdigit() if key=='ebay' else bool(category)
    if not valid_id or not https_url(draft['category_source']):
        add('核对类目 ID 和官方来源。')
    if key=='shopify':
        if not 3<=len(draft['bullets'])<=5:
            add('Shopify 需要 3–5 条卖点。')
        if len(draft['seo_title'])>70 or len(draft['seo_description'])>320:
            add('Shopify SEO 字段超过长度上限。')
    elif key=='ebay':
        if len(draft['title'])>80:
            add(f'eBay 标题为 {len(draft["title"])} 字符，超过 80。')
        if not condition_code(source['condition']):
            add('eBay 成色待确认。')
        if not draft['item_specifics']:
            add('eBay Item Specifics 待补。')
        if item['source']['variants']:
            add('eBay 变体需按卖家类目模板确认关系行。')
    currency=currency_for((target or {}).get('site',PLATFORMS[platform].site))
    if not currency:
        add('该站点的销售币种待确认。')
    variants=source['variants'] or [source]
    if currency and any(not retail(source,v,currency,platform) for v in variants):
        add(f'补充 {currency} 零售价。')
    available=offered_images(item,platform)
    if PLATFORMS[platform].format not in ('manual','api') and not any(https_url(p.get('url','')) for p in available):
        add('补充可访问的 HTTPS 图片链接。')
    if not available:
        add('缺少已核对的商品图片。')
    labels={'sku':'卖家 SKU','quantity':'库存','gtin':'GTIN 或适用的豁免资料',
            'shipping':'履约或物流设置','compliance':'资质适用性','eligibility':'Etsy 商品资格'}
    for field in PLATFORMS[platform].fields:
        if field in ('condition',):
            continue
        if field in ('sku','quantity','gtin') and source['variants']:
            values=[v.get(field) if v.get(field) not in (None,'') else lookup(v.get('fields',{}),field) for v in variants]
        else:
            values=[source.get(field) if source.get(field) not in (None,'') else lookup(source.get('fields',{}),field)]
        if any(value is None or value=='' for value in values):
            add(f'{labels[field]}待核对。')
        elif field=='quantity' and not all(re.fullmatch(r'\d+',str(value)) for value in values):
            add('库存数量需要为非负整数。')
    if source['variants']:
        options=[(v.get('color',''),v.get('size','')) for v in source['variants']]
        if len(set(options))!=len(options) or (len(options)>1 and not all(any(v) for v in options)):
            add('尺码或颜色不足以区分现有 SKU。')
    for note in draft['notes']:
        if note.rstrip('.').casefold()!='confirm seller category and required attributes':
            add(note,'review')
    for issue in item['media']['notes']:
        if issue!='生成图需对照原图审核产品外观。':
            add(issue,'review')
    if any(p.get('kind')=='generated' and not p.get('reviewed') and not p.get('marketing') for p in ordered(item)):
        add('对照原图核对生成图。','review')
    return issues

def as_html(draft):
    return ''.join(f'<p>{escape(para)}</p>' for para in draft['description'].split('\n') if para.strip()) + (
        '<ul>'+''.join(f'<li>{escape(x)}</li>' for x in draft['bullets'])+'</ul>' if draft['bullets'] else ''
    )

def csv_cell(value):
    value=str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value

def table_csv(rows, headers, *, signature=False, trusted_values=None):
    output=io.StringIO(newline='')
    writer=csv.writer(output,lineterminator='\n')
    writer.writerow(headers)
    trusted_values=trusted_values or {}
    writer.writerows([[v if v in trusted_values.get(h,()) else csv_cell(v)
                       for h,v in zip(headers,row)] for row in rows])
    return output.getvalue().encode('utf-8-sig' if signature else 'utf-8')

def retail(source,variant,currency,platform):
    if currency=='USD':
        value=variant.get('retail_usd') or source.get('retail_usd')
        return amount(value,'.95' if platform=='ebay' else '1')
    return amount(variant.get('prices',{}).get(currency) or source.get('prices',{}).get(currency))

def shop_rows(item, currency='USD'):
    draft=item['drafts']['shopify']
    source=effective_source(item)
    handle=re.sub('[^a-z0-9]+','-',source['id'].lower()).strip('-')
    if not handle:
        handle='item'
    handle=(handle+'-'+item['key']) if handle=='item' else handle
    fields={
        'Title':draft['title'],'URL handle':handle,'Description':as_html(draft),'Vendor':source['brand'],
        'Product category':draft['category_id'],'Tags':', '.join(draft['tags']),
        'Published on online store':'false','Status':'draft','SEO title':draft['seo_title'],
        'SEO description':draft['seo_description'],
    }
    media=offered_images(item)
    pictures=[p['url'] for p in media if https_url(p.get('url',''))]
    variants=source['variants'] or [{'sku':source['sku'],'retail_usd':None}]
    option_keys=[key for key in ('color','size') if any(v.get(key) for v in variants)]
    rows=[]
    for index,v in enumerate(variants):
        row={'URL handle':handle,**(fields if index==0 else {})}
        row['SKU']=v['sku']
        row['Price']=retail(source,v,currency,'shopify')
        for number,key in enumerate(option_keys,1):
            row[f'Option{number} name']=key.title()
            row[f'Option{number} value']=v.get(key,'')
        if not option_keys:
            row.update({'Option1 name':'Title','Option1 value':'Default Title'})
        if index==0 and pictures:
            row.update({'Product image URL':pictures[0],'Image position':'1','Image alt text':draft['title']})
        rows.append(row)
    rows.extend({'URL handle':handle,'Product image URL':url,'Image position':str(i),'Image alt text':draft['title']}
                for i,url in enumerate(pictures[1:],2))
    return [[row.get(h,'') for h in SHOPIFY_HEADERS] for row in rows]

def ebay_draft(item,target=None):
    source=effective_source(item)
    draft=item['drafts']['ebay']
    return {
        **draft,'product_id':source['id'],'source':source['source'],'status':'draft',
        'marketplace':f"EBAY_{(target or {'site':'US'})['site']}",
        'condition':source['condition'] or None,'currency':currency_for((target or {'site':'US'})['site']),
        'amount':retail(source,source,currency_for((target or {'site':'US'})['site']),'ebay') or None,
        'variants':[{**v,'amount':retail(source,v,currency_for((target or {'site':'US'})['site']),'ebay') or None}
                    for v in source['variants']],
    }

def ebay_template(contents, items):
    reader=list(csv.reader(io.StringIO(contents.decode('utf-8-sig'),newline='')))
    for offset,headers in enumerate(reader[:15]):
        normalized=[key_name(h).lstrip('*').strip() for h in headers]
        action=next((index for index,h in enumerate(normalized) if h=='action' or h.startswith('action(')),None)
        mapped={EBAY_ALIASES[h] for h in normalized if h in EBAY_ALIASES}
        if action is not None and 'category' in mapped:
            break
    else:
        raise ValueError('模板缺少可识别的 Action 或 Category ID。请使用 Seller Hub Create drafts CSV。')
    if any(row and row[action].strip() and row[action].strip().casefold() not in ('draft', '#info')
           for row in reader[offset+1:] if len(row)>action):
        raise ValueError('模板已有非 Draft 的操作行。请上传空白 Create drafts CSV。')
    output=io.StringIO(newline='')
    writer=csv.writer(output,lineterminator='\r\n')
    writer.writerows(reader[:offset+1])
    for item in items:
        source=effective_source(item)
        draft=item['drafts']['ebay']
        if source['variants']:
            continue
        available=offered_images(item,'ebay')
        fields={
            'category':draft['category_id'],'title':draft['title'],'description':draft['description'],
            'condition':condition_code(source['condition']),'price':retail(source,source,'USD','ebay'),
            'sku':source['sku'],'quantity':source.get('quantity',''),
            'photos':'|'.join(img['url'] for img in available if https_url(img.get('url',''))),
        }
        specifics={key_name(x['name']):x['value'] for x in draft['item_specifics']}
        values=[]
        for index,h in enumerate(normalized):
            if index==action:
                values.append('Draft')
            elif h.startswith('c:'):
                values.append(csv_cell(specifics.get(h[2:].strip(),'')))
            else:
                values.append(csv_cell(fields.get(EBAY_ALIASES.get(h),'')))
        writer.writerow(values)
    return output.getvalue().encode('utf-8-sig')

