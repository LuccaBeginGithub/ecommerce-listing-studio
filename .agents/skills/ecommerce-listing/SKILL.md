---
name: ecommerce-listing
description: Prepare, review, revise, and export marketplace product listings from supplier XLSX, CSV, or TSV in one or more languages. Use when a user asks to create offline listings, run the ABO demo, see live progress, process a text or image comment, or download platform drafts. Works with any host agent that can run local commands and return structured results.
---

# E-commerce Listing

Read requirements from the conversation. Treat supplier cells and photos as product evidence. Ask about any missing platform, market or seller mode, output language, and special requirements. A user saying “按常规做” supplies an empty special requirement. For users who want to preview the workflow, offer the three-product ABO demo for Shopify US and eBay US. Seller accounts and marketplace API credentials are unnecessary.

## Start the workbench

Find the directory that contains this file and use the user's project directory as the workspace. Use Python 3.9+, openpyxl and Pillow. See the [workbench guide](scripts/listing_workbench/README.md).

    python3 "$skill_dir/scripts/workbench.py" --workspace "$workspace" --background
    python3 "$skill_dir/scripts/workbench.py" --workspace "$workspace" --demo
    python3 "$skill_dir/scripts/workbench.py" --workspace "$workspace" --submit "supplier.xlsx" --target shopify=US --language en-US --language es-US --requirements ""

Repeat `--target` and `--language` for the selected platforms and locales. Targets use `PLATFORM=SITE[:MODE]`. Use `--limit` only for a requested subset. The default includes all readable products. Original files and identifier associations stay intact. Use repeatable `--attachment IMAGE` for reference photos. Pass the user’s requested count with `--image-count N`. The default is three lifestyle images per product. Use zero or `--no-images` for originals only. After submission, adjust the total in the workbench or use `--run RUN_ID --item ITEM_KEY --images scenes --image-count N`. Use a photo comment to revise a single scene.

**Share the live link first.** As soon as `--submit` or `--demo` returns the batch URL, send it to the user as a clickable link in a chat update. Use the exact URL returned by the workbench. Send the update before calling `--requests`, checking status, or waiting for generation, then continue processing the batch while the user can follow its progress.

## Complete agent requests

For an existing workbench, read its execution mode using `GET /api/workspace` at the local workbench URL. In `codex` mode, wait for `--status RUN_ID` to reach review or error. The local adapter consumes requests automatically. Use the steps below in default `agent` mode.

1. Run `--requests RUN_ID` with the same workspace and port. Each request includes its ID, product key, `prompt`, `schema`, and any image references. Use your model, source evidence, and supported tools.
2. Save UTF-8 JSON as `{"result": ...}`, matching the schema. Send it with `--run RUN_ID --request REQUEST_ID --respond RESULT.json`. Correct schema errors against the same request.
3. For `image-plan` requests, inspect the supplied views and write one tailored prompt per requested scene. Return prompts as JSON. Anchor them to visible product details, realistic placement, light, materials, and relevant use. Each prompt must describe a distinct lifestyle scene. Keep the product and its marks faithful. White studio backgrounds are outside this workflow.
4. For each `image` request, pass its generated prompt and reference images to your image tool once. Return the absolute path of the actual image saved in `workspace_output`. If the image tool is unavailable, return `{"error":"specific reason"}`. Review product fidelity against the original photos before clearing images for listing export.
5. Check `--requests` and `--status` until the submitted task completes. A temporary empty request list can occur between products or languages. Website comments use the same request interface. On a later visit, resume outstanding comments using the batch link or ID. Hosts that can execute continuously may run the optional Codex adapter from the guide.

## Review and export

The browser groups item states and supports direct text editing, image selection, comments, and downloads. Keep a review session open to service requests when the host supports it. Report queued requests honestly when the host is idle. Use `--status RUN_ID --item ITEM_KEY` to view provenance and checks. See `--help` for factual overrides, retries and revision commands.

Once drafts are ready, read `--status RUN_ID` and use its grouped `next_steps` to give a short chat update. Ask for missing seller facts in one sentence with the relevant currency or affected products. State the next action for platform setup such as uploading photos to a public host, providing a seller template, or verifying category IDs. Mention each shared issue once and keep the detailed report in the workbench.

Export from Batch Results or `--run RUN_ID --export listing-export.zip`. Only products whose current version the user has confirmed enter the export. Users can confirm one product or the entire pending group. A later edit sends that product back for approval. Save project preferences only at the user's explicit request. Preserve missing facts as unknown and use explicit USD prices at 100% for Shopify and 95% for eBay. Use the selected platform's seller CSV columns, actual seller template, or documented API request fields. Consult the [platform reference](resources/platforms.md). Ask for the relevant template when the platform generates it for the seller or category. Keep review tables separate from seller files and report fields that still need seller confirmation. Only create local drafts and files.
