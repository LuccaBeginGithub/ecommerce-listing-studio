# 平台输出与离线验收

所选站点和卖家模式来自任务要求。以下站点用于对照官方资料。商品必填资料不齐时，保留审阅稿，并在批次报告逐款列出缺项。

| 平台 | 参考站点及文件 | 官方资料 |
| --- | --- | --- |
| Shopify | US，商品 CSV；多语言使用资源 ID 和店铺翻译 CSV | [商品 CSV](https://help.shopify.com/en/manual/products/import-export/using-csv) · [翻译 CSV](https://help.shopify.com/en/manual/international/languages/csv-translations) |
| eBay | US，Seller Hub Create drafts CSV；当前单配置可按模板离线填充 | [Seller Hub 模板](https://pages.ebay.com/sh/reports/help/uploadable-file-feeds/) · [图片规则](https://www.ebay.com/help/policies/listing-policies/pictures-policy?id=4370) |
| Temu | Local V3 发品字段 JSON；半托管可填店铺下载的批量 Excel | [Temu Local V3](https://partner.temu.com/documentation?menu_code=fb16b05f7a904765aac4af3a24b87d4a&sub_menu_code=419748d505a3483f8d210d978cb813f8) · [半托管卖家中心](https://agentseller.temu.com/goods/list) |
| Shopee | MY，按 local 或 crossborder 输出录入稿及匹配的 Mass Upload 模板 | [Shopee Malaysia 指南](https://cdngarenanow-a.akamaihd.net/shopee/seller/seller_cms/e8420f9b3f575f9d9ed24e16256aa271/Mass%20Upload%20User%20Guide%20%28New%20UI%29%20MY.pdf) |
| Amazon | US，核对站点、商品类型、商品标识和卖家模板 | [Seller Central](https://sell.amazon.com/tools/seller-central) |
| Walmart Marketplace | US，区分 seller-fulfilled 和 WFS | [Bulk item setup](https://marketplacelearn.walmart.com/academy/Item%20setup/uploading-items-in-bulk) |
| TikTok Shop | US，核对末级类目和 Bulk Listing 文件 | [TikTok Shop Academy](https://seller-us.tiktok.com/university/essay?knowledge_id=428445525411626&role=1) |
| AliExpress | 海外商家新品接口字段；有经核实的卖家模板时可填写 | [AliExpress 发布接口](https://jaq-doc.alibaba.com/docs/api.htm?apiId=43561) |
| Lazada | MY，按 local 或 crossborder 核对类目及模板 | [Lazada Open Platform](https://open.lazada.com/apps/doc/doc?docId=120259&nodeId=30712) |
| Mercado Libre | MX，区分本地和 Global Selling | [墨西哥站批量上品](https://vendedores.mercadolibre.com.mx/aprender/nota/publica-muchos-productos-a-la-vez) |
| Etsy | 建草稿接口字段及图片，必填数据齐全的单配置可输出离线表单正文 | [Etsy 草稿字段](https://developers.etsy.com/documentation/tutorials/listings/) |
| WooCommerce | US，内置商品 CSV；核对使用版本及变体导入方式 | [内置 CSV 导入器](https://woocommerce.com/document/product-csv-importer-exporter/) |

Shopify 和 WooCommerce 的商品导出使用公开 CSV 规范。eBay 和需要账户模板的平台依赖真实卖家文件，获得模板前提供缺项报告与录入稿。店铺后台回执用于最终验证。项目按离线导出执行，无需用卖家凭证发送 API 请求。

审阅 CSV 和 JSON 用于核对商品资料。API 字段包保留接口命名及结构，缺项在 `quality-checks.json` 中逐款显示。Temu Local 和 AliExpress 海外商家接口字段仍需核对店铺、类目、变体或实拍要求。Etsy 变体需另行映射库存接口。eBay 可用已核对类目创建后台草稿，价格、成色、库存与图片可随后补齐。
