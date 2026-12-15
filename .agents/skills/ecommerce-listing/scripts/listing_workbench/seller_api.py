"""Build offline product fields from published seller API specifications."""

import json
import re
from decimal import Decimal
from urllib.parse import urlencode

from .catalog import currency_for
from .exports import effective_source, offered_images, retail
from .supplier import https_url

ETSY='https://developers.etsy.com/documentation/reference#createDraftListing'
TEMU='https://partner.temu.com/documentation?menu_code=fb16b05f7a904765aac4af3a24b87d4a&sub_menu_code=419748d505a3483f8d210d978cb813f8'
ALIEXPRESS='https://jaq-doc.alibaba.com/docs/api.htm?apiId=43561'


def positive_id(value):
    value=str(value or '')
    return int(value) if re.fullmatch('[0-9]{1,18}',value) and int(value)>0 else None


def quantity(record):
    value=str(record.get('quantity',''))
    return int(value) if re.fullmatch('[0-9]{1,10}',value) else None


def provided_fields(source, *keys):
    return {key:source['fields'].get(key) or source['fields'].get(key.replace('_',' ')) for key in keys}


def seller_spec(platform, target):
    if platform=='etsy':
        return 'createDraftListing',ETSY
    if platform=='temu' and target['mode']=='local':
        return 'temu.local.goods.v3.add',TEMU
    if platform=='aliexpress' and target['mode']=='local':
        return 'aliexpress.solution.schema.product.instance.post',ALIEXPRESS
    return None


def request_fields(item,platform,target,locale):
    source=effective_source(item)
    draft=item['drafts'][platform]
    currency=currency_for(target['site'])
    sku_rows=source['variants'] or [source]
    prices=[retail(source,v,currency,platform) if currency else None for v in sku_rows]
    category=positive_id(draft['category_id']) if https_url(draft['category_source']) else None
    urls=[p['url'] for p in offered_images(item,platform) if https_url(p.get('url',''))]
    missing=[]
    if not category:
        missing.append('经核对的站点类目 ID')
    if not draft['title'] or not draft['description']:
        missing.append('标题或描述')
    if any(not price for price in prices):
        missing.append(f'{currency or "店铺币种"} 已确认售价')
    if any(quantity(v) is None for v in sku_rows):
        missing.append('已确认的库存数量')
    if platform=='etsy':
        fields=provided_fields(source,'who_made','when_made','shipping_profile_id','readiness_state_id')
        if fields['who_made'] not in ('i_did','someone_else','collective'):
            fields['who_made']=None
        for name in ('shipping_profile_id','readiness_state_id'):
            fields[name]=positive_id(fields[name])
        missing.extend(name for name,value in fields.items() if value is None)
        if not source.get('eligibility'):
            missing.append('已核实的 Etsy 商品资格')
        if source['variants']:
            missing.append('变体需要独立的 Etsy updateListingInventory 字段映射')
        body={'title':draft['title'],'description':draft['description'],
              'quantity':quantity(source),'price':prices[0] or None,'taxonomy_id':category,**fields}
        if body['quantity'] is not None and body['quantity']<1:
            missing.append('Etsy 草稿的数量至少为 1')
        return body,missing
    if not urls:
        missing.append('符合该站点要求的商品图链接')
    if any(not row['sku'] for row in sku_rows):
        missing.append('确认的卖家 SKU')
    if platform=='temu':
        fields=provided_fields(source,'costTemplate','shipmentLimitDay','productType')
        # Spreadsheet keys are lowercased by the input parser.
        fields={key:source['fields'].get(key.lower()) or value for key,value in fields.items()}
        for key in ('shipmentLimitDay','productType'):
            fields[key]=positive_id(fields[key])
        if not fields['costTemplate']:
            missing.append('店铺运费模板 costTemplate')
        if not source.get('compliance'):
            missing.append('核对实际类目资质及素材要求')
        stock=[{'externalSkuId':row['sku'] or None,'quantity':quantity(row),
                'price':{'listPrice':{'amount':price or None,'currency':currency}},
                'variations':[{'name':name,'value':row[field]} for name,field in (('Color','color'),('Size','size')) if row.get(field)]}
               for row,price in zip(sku_rows,prices)]
        return {
            'type':'temu.local.goods.v3.add',
            'goodsBasic':{'goodsName':draft['title'],'goodsDesc':draft['description'],'bulletPoints':draft['bullets'],
                          'goodsCarouselImage':urls,'assignedPrimaryCatId':category,**fields},
            'skuList':stock,
        },missing
    fields=provided_fields(source,'product_units_type','shipping_template_id','service_template_id',
                           'shipping_preparation_time','package_weight','package_length','package_width',
                           'package_height','inventory_deduction_strategy')
    for name in ('package_weight','package_length','package_width','package_height'):
        value=fields[name]
        fields[name]=float(value) if re.fullmatch(r'[0-9]{1,8}(?:\.[0-9]{1,6})?',value or '') else None
    fields['shipping_preparation_time']=positive_id(fields['shipping_preparation_time'])
    missing.extend(name for name,value in fields.items() if value is None)
    if source['variants']:
        missing.append('根据实际类目格式映射 sku_attributes 和规格 ID')
    missing.append('核对授权店铺的 AliExpress 类目属性及枚举值')
    loc=locale.replace('-','_')
    payload={'category_id':category,'locale':loc,
             'title_multi_language_list':[{'locale':loc,'title':draft['title']}],
             'description_multi_language_list':[{'locale':loc,'module_list':[{'type':'html','html':{'content':draft['description']}}]}],
             'image_url_list':urls,**fields,
             'sku_info_list':[{'sku_code':row['sku'] or None,'inventory':quantity(row),
                               'price':int(Decimal(price)*100) if price and currency in ('USD','EUR','GBP') else None}
                              for row,price in zip(sku_rows,prices)]}
    if currency not in ('USD','EUR','GBP'):
        missing.append('核对店铺币种和接口价格单位')
    return {'product_instance_request':json.dumps(payload,ensure_ascii=False)},missing


def etsy_form(body):
    return urlencode({key:value for key,value in body.items() if value is not None})
