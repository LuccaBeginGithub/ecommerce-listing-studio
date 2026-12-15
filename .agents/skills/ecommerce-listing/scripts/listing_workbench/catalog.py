from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Platform:
    name: str
    site: str
    format: str
    reference: str
    modes: tuple = ()
    fields: tuple = ()


PLATFORMS = {
    'shopify': Platform('Shopify','US','csv','https://help.shopify.com/en/manual/products/import-export/using-csv'),
    'ebay': Platform('eBay','US','template','https://pages.ebay.com/sh/reports/help/uploadable-file-feeds/',
                     fields=('condition','quantity','sku')),
    'temu': Platform('Temu','US','template','https://partner.temu.com/documentation?menu_code=38e79b35d2cb463d85619c1c786dd303&sub_menu_code=d7943785ff2e4185976170f07924256e',
                     ('local','crossborder','managed'),('sku','quantity','shipping','compliance')),
    'shopee': Platform('Shopee','MY','template','https://cdngarenanow-a.akamaihd.net/shopee/seller/seller_cms/e8420f9b3f575f9d9ed24e16256aa271/Mass%20Upload%20User%20Guide%20%28New%20UI%29%20MY.pdf',
                       ('local','crossborder'),('sku','quantity','shipping')),
    'amazon': Platform('Amazon','US','template','https://sell.amazon.com/tools/seller-central',
                       fields=('sku','quantity','gtin','shipping')),
    'walmart': Platform('Walmart Marketplace','US','template','https://marketplacelearn.walmart.com/academy/Item%20setup/uploading-items-in-bulk',
                        ('seller-fulfilled','wfs'),('sku','gtin','shipping')),
    'tiktok': Platform('TikTok Shop','US','template','https://seller-us.tiktok.com/university/essay?knowledge_id=428445525411626&role=1',
                       fields=('sku','quantity','shipping','compliance')),
    'aliexpress': Platform('AliExpress','US','template','https://jaq-doc.alibaba.com/docs/api.htm?apiId=43561',
                            ('local','crossborder','managed'),('sku','quantity','shipping','compliance')),
    'lazada': Platform('Lazada','MY','template','https://open.lazada.com/apps/doc/doc?docId=120259&nodeId=30712',
                       ('local','crossborder'),('sku','quantity','shipping')),
    'mercadolibre': Platform('Mercado Libre','MX','template','https://vendedores.mercadolibre.com.mx/aprender/nota/publica-muchos-productos-a-la-vez',
                             ('local','global-selling'),('sku','quantity','shipping')),
    'etsy': Platform('Etsy','US','api','https://developers.etsy.com/documentation/tutorials/listings/',
                     fields=('quantity','shipping','eligibility')),
    'woocommerce': Platform('WooCommerce','US','csv','https://woocommerce.com/document/product-csv-importer-exporter/',
                            fields=('sku',)),
}


def targets_from_args(values, legacy, *, demo):
    pairs = []
    for value in values or []:
        platform, mark, context = value.partition('=')
        site, _, mode = context.upper().partition(':')
        if not mark:
            raise ValueError('目标格式为 PLATFORM=SITE[:MODE]。')
        pairs.append({'platform':platform,'site':site,'mode':mode.lower()})
    pairs.extend({'platform':p,'site':PLATFORMS[p].site,'mode':''} for p in legacy or [])
    if not pairs and demo:
        pairs = [{'platform':p,'site':'US','mode':''} for p in ('shopify','ebay')]
    return validate_targets(pairs)


def validate_targets(targets):
    if not isinstance(targets,list) or not targets:
        raise ValueError('请先确认目标平台和站点。')
    seen = set()
    clean = []
    for target in targets:
        if not isinstance(target,dict):
            raise ValueError('无效的上品目标。')
        platform,site,mode = (target.get(k,'') for k in ('platform','site','mode'))
        if not all(isinstance(v,str) for v in (platform,site,mode)) or platform not in PLATFORMS:
            raise ValueError('该平台尚未配置。')
        profile = PLATFORMS[platform]
        if not re.fullmatch(r'[A-Z]{2}(?:-[A-Z0-9]{2,6})?',site):
            raise ValueError(f'请填写 {profile.name} 对应的站点代码。')
        if profile.modes and mode not in profile.modes:
            raise ValueError(f'请确认 {profile.name} 的卖家模式：{", ".join(profile.modes)}')
        if (not profile.modes and mode) or platform in seen:
            raise ValueError('一个批次内每个平台使用一组站点和卖家设置。')
        seen.add(platform)
        clean.append({'platform':platform,'site':site,'mode':mode})
    return clean


def locales(settings):
    return settings.get('languages') or [settings['language']]


def scoped_drafts(item, settings, locale):
    if locale == locales(settings)[0]:
        return item['drafts']
    return item.get('localized',{}).get(locale,{})


def target_for(settings, platform):
    return next((target for target in settings.get('targets',[]) if target['platform']==platform),
                {'platform':platform,'site':PLATFORMS[platform].site,'mode':''})


def currency_for(site):
    return {
        'US':'USD','MY':'MYR','SG':'SGD','MX':'MXN','BR':'BRL','PH':'PHP','TH':'THB',
        'VN':'VND','ID':'IDR','TW':'TWD','GB':'GBP','UK':'GBP','CA':'CAD','AU':'AUD',
        'EU':'EUR','DE':'EUR','FR':'EUR','ES':'EUR','IT':'EUR','JP':'JPY','KR':'KRW',
        'CL':'CLP','CO':'COP','AR':'ARS','PE':'PEN','NZ':'NZD','HK':'HKD','PL':'PLN',
    }.get(site)
