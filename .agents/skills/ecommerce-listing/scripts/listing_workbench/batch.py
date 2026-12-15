"""Offline exports scoped to the platform, locale and saved revision."""

import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .catalog import PLATFORMS, currency_for, locales, scoped_drafts, target_for
from .exports import SHOPIFY_HEADERS, as_html, copy_checks, ebay_draft, ebay_template, effective_source, offered_images, retail, shop_rows, table_csv
from .media import eligible, ordered
from .supplier import https_url
from .seller_api import etsy_form, request_fields, seller_spec

WOO = ['Type','SKU','Name','Published','Description','Regular price','Categories','Tags','Images','Parent',
       'Attribute 1 name','Attribute 1 value(s)','Attribute 1 visible','Attribute 1 global',
       'Attribute 2 name','Attribute 2 value(s)','Attribute 2 visible','Attribute 2 global']
COMMON = ['Source product ID','SKU','Title','Description','Category ID','Brand','Color','Size',
          'Retail price','Currency','Stock','Image URLs']
FIELDS = {
    'temu': ['Seller mode','Fulfillment','Compliance','Product attributes'],
    'shopee': ['Seller mode','Parent SKU','Fulfillment','Product attributes'],
    'amazon': ['Parent SKU','Product ID (GTIN)','Fulfillment','Product attributes'],
    'walmart': ['Seller mode','Product ID (GTIN)','Fulfillment','Product attributes'],
    'tiktok': ['Parent SKU','Fulfillment','Compliance','Product attributes'],
    'aliexpress': ['Seller mode','Fulfillment','Compliance','Product attributes'],
    'lazada': ['Seller mode','Parent SKU','Fulfillment','Product attributes'],
    'mercadolibre': ['Seller mode','Fulfillment','Product attributes'],
    'etsy': ['Fulfillment','Listing eligibility','Product attributes'],
    'ebay': ['Condition','Item Specifics'],
}


def scope(item, settings, locale):
    return {**item, 'drafts':scoped_drafts(item,settings,locale)}


def entries(item, platform, target):
    source=effective_source(item)
    draft=item['drafts'][platform]
    currency=currency_for(target['site'])
    urls=', '.join(p['url'] for p in offered_images(item,platform) if https_url(p.get('url','')))
    for variant in source['variants'] or [source]:
        yield {
            'Source product ID':source['id'], 'SKU':variant.get('sku',''), 'Title':draft['title'],
            'Description':draft['description'], 'Category ID':draft['category_id'], 'Brand':source['brand'],
            'Color':variant.get('color',''), 'Size':variant.get('size','') or (
                source['fields'].get('size / capacity','') if not source['variants'] else ''),
            'Retail price':retail(source,variant,currency,platform) if currency else '', 'Currency':currency or '',
            'Stock':variant.get('quantity',''), 'Image URLs':urls, 'Parent SKU':source.get('sku','') if source['variants'] else '',
            'Product ID (GTIN)':variant.get('gtin',''), 'Seller mode':target['mode'],
            'Fulfillment':source.get('shipping',''), 'Compliance':source.get('compliance',''),
            'Product attributes':json.dumps(draft['item_specifics'],ensure_ascii=False),
            'Listing eligibility':source.get('eligibility',''), 'Condition':source['condition'],
            'Item Specifics':json.dumps(draft['item_specifics'],ensure_ascii=False),
            **{f'Source: {key}':value for key,value in {**source['fields'],**variant.get('fields',{})}.items()},
        }


def woo_rows(item,target):
    draft=item['drafts']['woocommerce']
    variants=item['source']['variants']
    records=list(entries(item,'woocommerce',target))
    common={'Name':draft['title'],'Published':'-1','Description':as_html(draft),'Categories':draft['category_path'].replace(' › ',' > '),
            'Tags':', '.join(draft['tags']),'Images':records[0]['Image URLs']}
    parent=effective_source(item)['sku'] or 'parent-'+item['key']+'-'+item['source']['id']
    if not variants:
        return [[{**common,'Type':'simple','SKU':records[0]['SKU'],'Regular price':records[0]['Retail price']}.get(h,'') for h in WOO]]
    fields=[field for field in ('Color','Size') if any(r[field] for r in records)]
    parent_attributes={}
    for index,field in enumerate(fields,1):
        parent_attributes.update({f'Attribute {index} name':field,f'Attribute {index} value(s)':', '.join(dict.fromkeys(r[field] for r in records)),
                                  f'Attribute {index} visible':'1',f'Attribute {index} global':'0'})
    rows=[{**common,**parent_attributes,'Type':'variable','SKU':parent}]
    for record in records:
        row={'Type':'variation','SKU':record['SKU'],'Parent':parent,'Name':draft['title'],'Published':'-1','Regular price':record['Retail price']}
        for index,field in enumerate(fields,1):
            row.update({f'Attribute {index} name':field,f'Attribute {index} value(s)':record[field],f'Attribute {index} global':'0'})
        rows.append(row)
    return [[row.get(h,'') for h in WOO] for row in rows]


def is_approved(item):
    return item['status']=='approved' and item.get('approved')==item['revision'] and bool(item.get('drafts'))


def group_issues(checks):
    groups={}
    for row in checks:
        for issue in row['issues']:
            group=groups.setdefault(issue['text'],{**issue,'products':[]})
            if row['product_id'] not in group['products']:
                group['products'].append(row['product_id'])
            if issue['level']=='block':
                group['level']='block'
    return sorted(groups.values(),key=lambda g:(g['level']!='block',-len(g['products'])))


def result_rows(item, platform, target, headers):
    variants=item['source']['variants']
    if headers==SHOPIFY_HEADERS:
        rows=shop_rows(item,currency_for(target['site']))
        product_rows=max(1,len(variants))
        return [(row,i if variants and i<product_rows else None,'image' if i>=product_rows else 'product' if i==0 else 'variant')
                for i,row in enumerate(rows)]
    if headers==WOO:
        return [(row,i-1 if variants and i else None,'product' if i==0 else 'variant')
                for i,row in enumerate(woo_rows(item,target))]
    return [([record[h] for h in headers],i if variants else None,'product' if i==0 else 'variant')
            for i,record in enumerate(entries(item,platform,target))]


def preview(run, platform, locale):
    settings=run['settings']
    if platform not in settings['platforms'] or locale not in locales(settings):
        raise ValueError('请选择本批次已经配置的平台和语言。')
    target=target_for(settings,platform)
    profile=PLATFORMS[platform]
    if platform=='shopify' and locale==locales(settings)[0]:
        headers=SHOPIFY_HEADERS
    elif platform=='woocommerce':
        headers=WOO
    else:
        headers=COMMON+FIELDS.get(platform,[])
    spec=seller_spec(platform,target)
    format_label=('按官方 CSV 列整理的审阅稿' if headers in (SHOPIFY_HEADERS,WOO) else
                  '翻译审阅稿' if platform=='shopify' else
                  '审阅稿 · 另附接口字段' if spec else '审阅稿 · 需卖家模板')
    rows=[]
    row_refs=[]
    checks=[]
    done=[]
    for item in run['items']:
        scoped=scope(item,settings,locale)
        issues=copy_checks(scoped,platform,target)
        if item['status'] in ('queued','generating','images','revising','error') and platform in scoped['drafts']:
            issues.append({'level':'review','text':'使用上一已保存版本。'})
        if item.get('error'):
            issues.append({'level':'review','text':item['error']})
        if platform=='shopify' and locale!=locales(settings)[0]:
            issues.append({'level':'review','text':'需要店铺翻译 CSV 的资源 ID，当前输出翻译草稿。'})
        if profile.format=='template':
            issues.append({'level':'review','text':'需要匹配卖家站点、类目和模式的模板。'})
        if spec and platform in scoped['drafts']:
            issues.append({'level':'review','text':'ZIP 另附对齐官方接口字段的离线数据，店铺信息与权限需核对。'})
            _,missing=request_fields(scoped,platform,target,locale)
            issues.extend({'level':'review','text':f'接口待补：{field}'} for field in missing)
        if platform=='ebay' and 'ebay' in scoped['drafts'] and ebay_draft_candidate(scoped):
            issues.append({'level':'review','text':'符合单配置 Seller Hub 建草稿的前置条件，使用店铺原始模板。'})
        if platform=='woocommerce' and not scoped['source']['variants'] and not scoped['source']['sku']:
            issues.append({'level':'block','text':'WooCommerce 复用商品 SKU 需要卖家确认。'})
        checks.append({'key':item['key'],'product_id':item['source']['id'],'revision':item['revision'],
                       'status':item['status'],'issues':issues})
        if platform not in scoped['drafts']:
            continue
        done.append(scoped)
        for row,variant,kind in result_rows(scoped,platform,target,headers):
            rows.append(row)
            row_refs.append({'item':item['key'],'variant':variant,'kind':kind})
    return {'platform':platform,'site':target['site'],'mode':target['mode'],'language':locale,
            'format':profile.format,'format_label':format_label,'reference':profile.reference,'headers':headers,
            'native_ready_count':sum(not any(i['level']=='block' for i in row['issues']) for row in checks)
                if headers in (SHOPIFY_HEADERS,WOO) and locale==locales(settings)[0] else 0,
            'rows':rows,'row_refs':row_refs,'checks':checks,'issue_groups':group_issues(checks),
            'currency':currency_for(target['site']),
            'approved_count':sum(is_approved(i) for i in done),'saved_count':len(done)},done


def write_json(zip_file, path, value):
    zip_file.writestr(path,json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def ebay_draft_candidate(item):
    draft=item['drafts']['ebay']
    return (not item['source']['variants'] and draft['category_id'].isascii() and draft['category_id'].isdigit()
            and https_url(draft['category_source']) and len(draft['title'])<=80)


def make_bundle(run, template=None, *, platform=None, locale=None, marketing=False, template_name='', bindings=None):
    settings=run['settings']
    platforms=[platform] if platform else settings['platforms']
    languages=[locale] if locale else locales(settings)
    if any(p not in settings['platforms'] for p in platforms) or any(l not in locales(settings) for l in languages):
        raise ValueError('请选择本批次已经配置的平台和语言。')
    if template and (not platform and len(platforms)!=1):
        raise ValueError('请选择要填充卖家模板的平台。')
    approved=[item for item in run['items'] if is_approved(item)
              and any(p in scoped_drafts(item,settings,l) for p in platforms for l in languages)]
    if not approved:
        raise ValueError('请先确认要导出的商品。')
    run={**run,'items':approved}
    report={'run':run['id'],'input_issues':run.get('input_issues',[]),'outputs':[]}
    marketing_assets=[]
    buffer=io.BytesIO()
    with ZipFile(buffer,'w',ZIP_DEFLATED) as bundle:
        if not marketing:
            for p in platforms:
                for language in languages:
                    view,items=preview(run,p,language)
                    prefix=f'{p}/{language}'
                    ready_keys={row['key'] for row in view['checks'] if not any(i['level']=='block' for i in row['issues'])}
                    ready=[item for item in items if item['key'] in ready_keys]
                    if not items:
                        report['outputs'].append({k:v for k,v in view.items() if k not in ('rows','headers','row_refs')})
                        continue
                    bundle.writestr(f'{prefix}/review-draft.csv',table_csv(view['rows'],view['headers'],trusted_values={'Published':{'-1'}} if p=='woocommerce' else None))
                    target=target_for(settings,p)
                    if p=='ebay':
                        write_json(bundle,f'{prefix}/listing-drafts.json',[
                            ebay_draft(item,target) for item in items])
                    else:
                        write_json(bundle,f'{prefix}/listing-drafts.json',[
                            {'source_id':item['source']['id'],'revision':item['revision'],
                             'copy':item['drafts'][p],'skus':list(entries(item,p,target))}
                            for item in items])
                    files=[]
                    spec=seller_spec(p,target)
                    if spec:
                        operation,reference=spec
                        api_reports=[]
                        for item in items:
                            body,missing=request_fields(item,p,target,language)
                            filename=f'{prefix}/api-fields/{item["key"]}.json'
                            write_json(bundle,filename,body)
                            if p=='etsy' and not missing:
                                bundle.writestr(f'{prefix}/api-fields/{item["key"]}.form',etsy_form(body))
                            api_reports.append({'product_id':item['source']['id'],'file':filename,'missing':missing})
                        view['api_fields']={'operation':operation,'reference':reference,'items':api_reports}
                    if p=='shopify' and ready and language==locales(settings)[0]:
                        name=f'{prefix}/products-import.csv'
                        bundle.writestr(name,table_csv([row for item in ready for row in shop_rows(item,currency_for(target['site']))],SHOPIFY_HEADERS))
                        files.append(name)
                    if p=='woocommerce' and ready and language==locales(settings)[0]:
                        name=f'{prefix}/products-import.csv'
                        bundle.writestr(name,table_csv([row for item in ready for row in woo_rows(item,target)],WOO,trusted_values={'Published':{'-1'}}))
                        files.append(name)
                    seller_file_count=len(ready) if files else 0
                    if template and language==languages[0]:
                        try:
                            if p=='shopify' and language!=locales(settings)[0]:
                                from .templates import translations
                                name=f'{prefix}/translations-import.csv'
                                content=translations(template,items,bindings or {},language)
                            elif p=='ebay' and not bindings and target['site']=='US':
                                eligible_items=[item for item in items if ebay_draft_candidate(item)]
                                if not eligible_items:
                                    raise ValueError('当前没有已核对类目且为单配置的 eBay 商品。')
                                name=f'{prefix}/seller-hub-drafts.csv'
                                content=ebay_template(template,eligible_items)
                                seller_file_count=len(eligible_items)
                            elif p not in ('shopify','woocommerce','etsy') and bindings:
                                from .templates import fill
                                name=f'{prefix}/seller-template{Path(template_name).suffix.lower()}'
                                content=fill(template,template_name,bindings,items,p,target,entries)
                                seller_file_count=len(items)
                            else:
                                raise ValueError('模板待提供字段映射，或商品仍有待补资料。')
                            bundle.writestr(name,content)
                            files.append(name)
                        except (ValueError,KeyError,UnicodeError) as exc:
                            view['template_issue']=str(exc)
                    view['import_files']=files
                    view['ready_count']=seller_file_count
                    report['outputs'].append({k:v for k,v in view.items() if k not in ('rows','headers','row_refs')})
        for item in run['items']:
            if not any(all_scoped.get(p) for p in platforms
                       for all_scoped in (scoped_drafts(item,settings,l) for l in languages)):
                continue
            selected=[]
            prefix=f'products/{item["key"]}'
            for index,photo in enumerate(ordered(item),1):
                if photo.get('language') and photo['language'] not in languages:
                    continue
                if photo.get('marketing') and not marketing:
                    if photo.get('path') and (path:=Path(photo['path'])).is_file():
                        name=f'marketing/{item["key"]}/{index:02d}-{path.name}'
                        bundle.write(path,name)
                        marketing_assets.append({'product_id':item['source']['id'],'revision':item['revision'],
                                                 'language':photo.get('language'),'file':name})
                    continue
                if marketing!=bool(photo.get('marketing')) or (not marketing and not any(eligible(photo,p) for p in platforms)):
                    continue
                entry={k:v for k,v in photo.items() if k!='path'}
                if photo.get('path'):
                    path=Path(photo['path'])
                    if path.is_file():
                        name=f'{prefix}/images/{index:02d}-{path.name}'
                        bundle.write(path,name)
                        entry['file']=name
                selected.append(entry)
            if not marketing or selected:
                source={**item['source'],'images':selected}
                write_json(bundle,f'{prefix}/product.json',{'source':source,'revision':item['revision'],'seller_confirmed':item.get('overrides',{})})
        if marketing_assets:
            report['marketing_assets']=marketing_assets
        write_json(bundle,'quality-checks.json',report)
    return buffer.getvalue()
