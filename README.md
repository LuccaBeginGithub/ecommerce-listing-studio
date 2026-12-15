# E-commerce Listing Studio — AI Product Listing Skill

English · [简体中文](README.zh-CN.md)

## 1. Project overview

A supplier may send one spreadsheet with a photo in each row, while a listing operator needs a title, specifications, selling points and images for each storefront. Moving those details by hand means repeatedly matching photos to SKUs, rewriting copy for each market and checking which facts the supplier actually provided.

This Skill gives a host agent and a local review workbench a repeatable workflow. The operator can trace a draft back to its source row, request changes to a field or photo, and export confirmed versions for store import.

## 2. Worked example

**Before · Supplier workbook**

![The Products worksheet with three rows of specifications and six embedded photos](docs/images/supplier-workbook.png)

**After · Review in the workbench**

![Shopify US draft for the Stone & Beam vase with three generated lifestyle images, title, description and selling points](docs/images/workbench-listing.png)

![Editing the eBay title with the description, category, product attributes and comment controls in view](docs/images/workbench-review.png)

The sample sheet adapts Amazon Berkeley Objects catalog data and photos © Amazon.com (CC BY 4.0). The workbench shows generated scenes based on the original photos. [Source and credits](.agents/skills/ecommerce-listing/resources/demo/README.md)

## 3. Core features and design

```mermaid
flowchart TD
    A[Supplier table and photos] --> B[Python · match rows, SKUs and images]
    B --> C[Model · draft platform copy from supplier fields]
    B --> D[Model and image tool · inspect photos, plan and generate scenes]
    C --> E[Python · validate and save drafts and assets]
    D --> E
    E --> F[Operator · compare with originals, edit and confirm]
    F --> G[Python · package confirmed versions and report gaps]
```

- **Product evidence.** The parser maps Chinese and English column names, joins variants by product ID and records the source file, sheet and row. For embedded photos it also records the cell and image hash. Unsupported facts such as stock, price and warranty stay unknown.
- **Copy and images.** The host returns structured titles, descriptions, attributes and selling points for the requested platforms and languages. For new scenes it reads local reference photos and writes a separate prompt for each image. The operator checks product fidelity and can add a verified caption in the workbench.
- **Reuse.** The Skill defines the host’s request/response protocol. Python handles parsing, validation, revision tracking and export. Platform references and the demo travel with the Skill, so another host that can run local commands and return structured results can use the same workflow. [Skill instructions](.agents/skills/ecommerce-listing/SKILL.md) · [Workbench scripts](.agents/skills/ecommerce-listing/scripts/listing_workbench/) · [Platform reference](.agents/skills/ecommerce-listing/resources/platforms.md)

## 4. Usage

1. Download the [Skill ZIP](ecommerce-listing.zip?raw=true) and extract the `ecommerce-listing` folder into your agent’s skills directory.
2. Give the agent your supplier spreadsheet (XLSX, CSV or TSV), product photos and listing requirements, including platform, market and language.
3. Open the workbench link to follow progress, review the copy and images, and edit or request changes.
4. Confirm the product drafts, then export the listing package from **Batch Results**.
