# AI 上品工作台

在支持 Skill 或能读取 `SKILL.md` 的 Agent 中提交 XLSX、CSV 或 TSV，并说明平台、站点、语言和本次要求。工作台同一个批次共享原始商品、SKU 和图片。正式批次默认处理全部可读取商品。

## 安装和启动

复制完整的 `ecommerce-listing/` 到宿主的 Skill 安装位置。运行环境需要 Python 3.9+、openpyxl、Pillow、可读写工作区和本机端口。可用虚拟环境安装依赖。

    python3 -m pip install -r /path/to/ecommerce-listing/scripts/listing_workbench/requirements.txt
    python3 /path/to/ecommerce-listing/scripts/workbench.py --workspace /path/to/project --background
    python3 /path/to/ecommerce-listing/scripts/workbench.py --workspace /path/to/project --demo

演示包含三款 ABO 商品和六张内嵌原图。新批次默认由 Agent 看图先写三条商品专属提示词，再逐条生成三张场景图。用 `--image-count N` 指定每款张数，默认 3。用 0 或 `--no-images` 时仅使用原图。生成后可在工作台调整数量，增加时只生成差额，减少时按图片顺序保留前几张。单张场景图可用图中评论重做。平台和语言为 Shopify US、eBay US 及美式英语。正式批次示例为 `--submit supplier.xlsx --target shopify=US --language en-US --language es-US --requirements ""`。具体模式见[平台支持](../../resources/platforms.md)。

工作台通过 `--requests RUN_ID` 将任务交给调用 Skill 的 Agent，Agent 用 `--run RUN_ID --request REQUEST_ID --respond result.json` 完成请求。图片评论和文案评论走同一接口。默认模式由当前 Agent 回应，通用宿主无需安装 Codex。可在启动时用 `--engine codex` 由已登录的 Codex CLI 自动回应，前提是主机和可用的代理工具能运行。Agent 暂时离线时，评论留在批次中，Agent 返回后读取已有请求；超时可在网页重试。

## 工作台和下载

- 商品进度可进行文案编辑、设主图、调整顺序、移除图、评论和确认。点击图可预览，并可选中区域评论。商品主体外观经核对后，生成图可加入图片包。
- 批次结果展示审阅表格、离线校验状态、缺项与参考资料，结果页的「下载平台包」按所选平台和语言生成一个 ZIP。平台文件和可用的营销素材同包，营销素材保存在 `marketing/`。导出只包含当前已确认的商品。待审批可批量或逐款确认，编辑后需重新确认。
- Shopify 以首个语言为店铺默认语言。附加语言保存为翻译草稿。导入译文需提供店铺导出的翻译模板及商品 ID 与资源 ID 的映射。WooCommerce 输出内置导入器 CSV，使用 11.1 以前版本导入变体时，应先导入父商品。
- 依赖店铺模板的上品资料默认提供字段录入稿。拿到站点、类目、经营模式匹配的模板后，用真实模板核验字段和变体布局。填充出来的文件须经店铺导入反馈确认。
- 可在聊天中补充明确零售价、成色或公开图片链接。偏好可在提交评论时明确保存，可在聊天中查看和撤销。

相对文件路径以工作区为基准。批次、版本、图片和偏好写入工作区的 `.listing-workbench/`。默认端口 8765。多个工作区可各用不同的 `--port`。运行文件、正式素材、店铺模板和偏好保留在各自工作区。

## 卖家模板对照

结果页支持为选定平台、语言选择当前账户的空白模板。Shopify 翻译的映射为 `{"resource_ids":{"原表商品ID":"Shopify资源ID"}}`。如果店铺模板把美国西语标为 `es`，可明确添加 `"store_locale":"es"`，多市场模板可指定 `"market"`。eBay US 单配置可填充识别到的 Seller Hub Create drafts CSV。其余 CSV/XLSX 需明确提供映射，必填名称按模板原文。示例中的列名用于说明写法。

    {
      "sheet": "Products",
      "header_row": 1,
      "first_data_row": 3,
      "verified_context": {"platform":"shopee","site":"MY","mode":"local"},
      "category_ids": ["validated-category"],
      "variant_layout_verified": false,
      "required": ["Product Name","Seller SKU"],
      "columns": {"Product Name":"Title","Seller SKU":"SKU"}
    }

列来源使用结果页录入稿的字段名，例如 `Title`、`SKU`、`Retail price`。常量可写成 `{"constant":"已核实的值"}`。需要专属父子行、类目表单或复杂预置公式的模板，应保留录入稿并附卖家模板核对结果。

模板字段可以指定 Excel 数值类型，例如 `{"field":"Stock","type":"integer"}` 或 `{"field":"Retail price","type":"decimal"}`。源表中的补充列也可用 `Source: 列名` 映射，列名按读取后的规范形式填写。
