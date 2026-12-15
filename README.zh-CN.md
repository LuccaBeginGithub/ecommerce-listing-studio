# E-commerce Listing Studio — AI Product Listing Skill

[English](README.md) · 简体中文

## 1. 项目概览

供应商可能只发来一张每行附图的规格表，跨境电商运营却要为每个店铺准备标题、规格、卖点和配图。每换一个市场，都要重新核对图片对应哪个 SKU、改写文案，并确认哪些信息确有供应商资料支持。

这个 Skill 把这些步骤整理成可复用的流程，由宿主 Agent 和本地工作台配合完成。运营可以从草稿追溯到源表行，对单个字段或图片提出修改，再导出已确认的版本供店铺导入。

## 2. 实际案例

**处理前 · 供应商 Excel 规格表**

![Products 工作表中的三款商品、规格和六张内嵌原图](docs/images/supplier-workbook.png)

**处理后 · 在工作台审核上品草稿**

![Shopify 美国站的 Stone & Beam 花瓶草稿，含三张生成场景图、标题、描述和卖点](docs/images/workbench-listing.png)

![编辑 eBay 标题时，可同时核对描述、类目和商品属性，并对字段发表评论](docs/images/workbench-review.png)

示例表格改编自 Amazon Berkeley Objects 商品目录，数据与原图 © Amazon.com（CC BY 4.0）。工作台中的场景图根据原图生成。[来源与署名](.agents/skills/ecommerce-listing/resources/demo/README.md)

## 3. 核心功能与设计

```mermaid
flowchart TD
    A[供应商表格与商品原图] --> B[Python · 关联商品行、SKU 和图片]
    B --> C[模型 · 根据供应商字段撰写平台文案]
    B --> D[模型与生图工具 · 识别商品外观、规划并生成场景图]
    C --> E[Python · 校验并保存草稿与素材]
    D --> E
    E --> F[运营 · 对照原图、修改并确认]
    F --> G[Python · 打包已确认版本并列出缺项]
```

- **商品资料与溯源。** 解析脚本识别中英文列名，按商品 ID 关联变体，并记录源文件、工作表和行号。内嵌图片另存单元格位置和图片哈希。库存、价格、保修等信息缺少依据时保留为未知。
- **文案与图片。** 宿主按目标平台和语言返回结构化的标题、描述、属性和卖点。生成新场景时，模型读取本地参考图，为每张图单独编写提示词。运营核对商品外观后，可在工作台添加经核实的卖点文案。
- **复用方式。** Skill 定义宿主如何接收请求和返回结果，Python 负责解析、校验、版本记录和导出。平台资料和演示样例随 Skill 分发，能执行本地命令并返回结构化结果的宿主可复用这套流程。[Skill 说明](.agents/skills/ecommerce-listing/SKILL.md) · [工作台脚本](.agents/skills/ecommerce-listing/scripts/listing_workbench/) · [平台参考](.agents/skills/ecommerce-listing/resources/platforms.md)

## 4. 使用方法

1. 下载 [Skill ZIP](ecommerce-listing.zip?raw=true)，解压后将 `ecommerce-listing` 文件夹放入 Agent 的 Skill 目录。
2. 向 Agent 提供供应商表格（XLSX、CSV 或 TSV）、商品图片和上品要求，注明平台、市场及语言。
3. 打开工作台链接查看进度，审核文案和图片，直接编辑或提出修改意见。
4. 确认商品草稿后，在「批次结果」中导出上品资料包。
