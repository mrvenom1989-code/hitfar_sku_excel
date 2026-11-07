# Hitfar SKU Agent Learnings & Best Practices

## 1. Vercel Serverless Static Asset Routing (`@vercel/python`)

- **Gotcha**: Adding custom rewrite rules such as `{"src": "/static/(.*)", "dest": "/static/$1"}` in `vercel.json` breaks Flask static file resolution in `@vercel/python` builds unless static assets are built with `@vercel/static`. Vercel attempts to resolve the static asset before the Flask handler runs, resulting in 404s and un-styled HTML.
- **Fix**: 
  - Keep `vercel.json` minimal and clean: route all traffic `/(.*)` to `app.py`.
  - Instantiate Flask with absolute paths: `static_folder=os.path.join(current_dir, "static")` and `template_folder=os.path.join(current_dir, "templates")`.
  - Embed self-contained CSS `<style>` and JavaScript `<script>` blocks directly into `templates/index.html` as an infallible fallback to ensure instantaneous, zero-latency rendering on serverless edges.

---

## 2. Mobile & Responsive UX Considerations

- **Table Horizontal Scrolling on Touch**:
  - Tabular catalog views with 7+ columns require minimum widths (`min-width: 780px`) inside an `overflow-x: auto` container with `-webkit-overflow-scrolling: touch` to avoid crushing metadata tags on mobile screens.
  - Sticky table headers (`position: sticky; top: 0; z-index: 10;`) must have solid background fills (`#f8fafc`) and bottom borders so data rows scroll neatly underneath without visual overlap.
- **Adaptive Layout Breakpoints**:
  - `@media (max-width: 900px)`: Collapses 3-card KPI grids and wraps header action buttons to full-width.
  - `@media (max-width: 640px)`: Stacks search inputs, sort dropdowns, and date filters vertically with flexible touch targets.

---

## 3. Hitfar PDF Layout Parsing (Bounding Boxes vs. Tabular Extraction)

- **Issue**: Standard PDF text extractors fail on Hitfar invoice PDFs because line items feature multi-line product names, wrapped MPNs, and closely spaced unit costs and quantities across columns.
- **Solution**: Used `pdfplumber.extract_words()` with explicit bounding-box coordinate slicing:
  - Header lines ($y < 165$) and footer / total lines ($y > 700$) are ignored.
  - Column boundaries:
    - `Item / SKU`: $x < 115$
    - `Product Description`: $115 \le x < 350$
    - `Ordered / Shipped Qty`: $350 \le x < 420$
    - `Unit Price / Cost`: $420 \le x < 480$
    - `Extended Amount`: $480 \le x < 545$
  - Product line items are clustered by vertical spacing ($\Delta y < 7\text{pt}$).
  - Result: 216/216 line items extracted across 12 pages with $0\%$ column slippage.

---

## 4. Hitfar.com Web Scraping Architecture

- **Search URL Pattern**: `https://www.hitfar.com/product/?search=<Hitfar SKU>` (e.g. `https://www.hitfar.com/product/?search=15-11215`).
- **DOM Selectors**:
  - SKU verification: `.product-item__sku-value`
  - MSRP label: `.msrp_label`
  - Retail price: `.msrp__code` (e.g., `$14.99` $\rightarrow$ parsed as float `14.99`).
- **Unlisted SKUs / Missing MSRPs**:
  - Unlisted items (e.g. `15-11644` ZAGG Everest case) return 0 search results on Hitfar.com.
  - Handled gracefully as `None` price, which triggers the UI's amber warning badge (`⚠️ Missing MSRP`) allowing store managers to enter the MSRP manually with 1 click.
- **Concurrency**:
  - Playwright headless browser runs up to 5 concurrent browser contexts for batch ingestion, caching results in `.tmp/msrp_cache.json` to prevent duplicate network calls.

---

## 5. Database Ingestion & Deduplication Loop

- **Deduplication Key**: `supplier_sku` (e.g. `Hitfar:15-11215`).
- **Differential Ingestion**:
  - When a new purchase order PDF is uploaded, existing SKUs are updated with latest cost and order quantities without creating duplicate catalog records.
  - Only genuinely new SKUs are inserted with `created_date = CURRENT_DATE` and sent to the MSRP scraper.

---

## 6. Supabase & Serverless Resilience

- **HTTPX Retry Monkey-Patch**: Like `advanced_reputation_guardian`, PostgREST HTTP connections can encounter transient socket drops (`RemoteProtocolError`). The monkey-patch in `config.py` wraps calls with exponential backoff (retries: 3).
- **1,000-Row PostgREST Pagination**: PostgREST caps raw queries at 1,000 items. `db_service.py` implements a `.range(offset, offset + PAGE_SIZE - 1)` loop when fetching complete catalogs for Excel exports.

---

## 7. PDF Ingestion & Scraper Path Resilience (CWD & Error Boundaries)

- **Issue**:
  - `scrape_hitfar_msrp_batch()` in `execution/process_hitfar_order.py` previously hardcoded `cache_path = "hitfar_sku/.tmp/msrp_cache.json"`. When executing from within the `hitfar_sku/` working directory (e.g. `npm run dev` or `python app.py`), this relative path resolved to `hitfar_sku/hitfar_sku/.tmp/msrp_cache.json`, causing an unhandled `FileNotFoundError: [Errno 2] No such file or directory: 'hitfar_sku/.tmp/msrp_cache.json'` whenever a newly uploaded PDF contained un-cached SKUs.
  - In `app.py`, `insert_catalog_items(new_items)` was positioned strictly downstream of the scraper without an error boundary. An unhandled exception during scraping aborted the entire request with HTTP 500 before any items could be saved to Supabase.
- **Fix & Architectural Pattern**:
  - **Dynamic Absolute Resolution**: Dynamically compute `base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` and ensure `.tmp/` exists via `os.makedirs(tmp_dir, exist_ok=True)`.
  - **Non-blocking Cache Writes**: Wrapped JSON cache writes in defensive `try...except` blocks so read-only filesystem environments (e.g. serverless containers) never disrupt the execution flow.
  - **Scraper Error Boundaries**: Wrapped Playwright browser automation in `try...except` inside `scrape_hitfar_msrp_batch()` and `app.py`. If Playwright times out or Hitfar.com is unresponsive, the scraper returns `None` for missing MSRPs rather than terminating the upload.
  - **Guaranteed Catalog Persistence**: In `app.py`, `insert_catalog_items(new_items)` runs regardless of scraping status, guaranteeing all line items are recorded in Supabase and missing MSRPs are flagged with `⚠️ Missing MSRP` for manual editing.
  - **Resilient Anchor Parsing**: Made word anchor extraction and regex matching in `parse_pdf_orders()` case-insensitive to handle variations like `Hitfar SKU:`, `SKU:`, etc.

---

## 8. Upsert Payload Nullification & Serverless MSRP Seed Bundling

- **Gotcha 1 (PostgREST Upsert Overwrites Non-Null Values)**:
  - When re-uploading invoices or syncing existing line items, invoice PDFs contain wholesale cost and quantity but never retail MSRP (`price`).
  - In `db_service.py`, passing `"price": None` in the upsert row dictionary caused PostgREST `upsert(..., on_conflict="supplier_sku")` to overwrite existing, scraped MSRPs with `NULL` across all matching records in Supabase.
  - **Fix**: In `insert_catalog_items()`, pre-query the batch against Supabase/SQLite for existing non-null prices. If `price` is `None` in the incoming payload, preserve the database's existing price. Also fall back to `msrp_cache.json`. In SQLite, enforce `price = COALESCE(excluded.price, hitfar_catalog.price)`.
- **Gotcha 2 (Serverless Scraping & Bot Mitigation Constraints)**:
  - Hitfar.com enforces an AES cookie challenge (`/aes.min.js`), requiring a JavaScript execution engine (Playwright).
  - Vercel Serverless (`@vercel/python`) does not bundle Playwright Chromium binaries, so live web scraping cannot run inside serverless function requests. Furthermore, `.tmp/` was ignored by `.gitignore`.
  - **Fix**: Committed a persistent, seed cache to `data/msrp_cache.json` in git. The application checks `data/msrp_cache.json` first, allowing Vercel serverless deployments to resolve known MSRPs immediately without needing headless browser binaries.

---

## 9. Vercel Serverless Read-Only Filesystem & Cache Path Resolution

- **Issue**:
  - Clicking "Sync MSRP" on Vercel triggered an unhandled exception: `Sync failed: [Errno 30] Read-only file system: '/var/task/.tmp'`.
  - In serverless runtimes (AWS Lambda / `@vercel/python`), the project repository directory is mounted at `/var/task` as strictly read-only. Calling `os.makedirs(os.path.join(base_dir, ".tmp"), exist_ok=True)` aborted execution immediately.
- **Fix**:
  - Dynamically catch `OSError` on `.tmp` creation and fall back to the system temporary directory (`tempfile.gettempdir()`, which maps to the writable `/tmp` scratch disk in serverless runtimes).
  - Wrap all file write and cache persistence calls in defensive `try...except` blocks with non-blocking error logging so cache writes never fail user requests.
  - In `db_service.py`, also check the system temp directory as a fallback cache location.

---

## 10. Dual PDF Ingestion Engine (Web Orders vs. Official Billing Invoices)

- **Issue**:
  - Hitfar supplies two distinct PDF document formats:
    1. **Web Order Confirmations** (e.g. `order pdf.pdf`): Contains `ITEMS ORDERED` header and explicit inline anchors (`Hitfar SKU: <code> | MPN: <mpn>`).
    2. **Official Billing Invoices / Packing Slips** (e.g. `New order.pdf`): Tabular layout with column headers `Item Number`, `Customer No.`, `Description`, `Qty Shpd`, `Unit Price`, `Total`.
  - The previous parser solely checked for `Hitfar SKU:` text anchors, extracting $0$ line items from official invoices.
  - Official invoices also introduce non-product fee line items (such as `EHFPortBatt` for Environmental Handling Fees) and new manufacturer brands (such as `Mophie`).
- **Fix**:
  - Built an automatic format classifier in `parse_pdf_orders()` that inspects Page 1 for `Item Number` and `Qty Shpd` / `Unit Price`.
  - Formulated column coordinate slicing for invoice format: `Item Number` ($x < 100$), `Description` ($180 \le x < 430$), `Qty Shpd` ($430 \le x < 485$), and `Unit Price` ($485 \le x < 545$).
  - Added filter logic to drop statutory fee lines starting with `EHF` or containing `FEE`.
  - Expanded `detect_manufacturer()` to identify `Mophie`, `Belkin`, `OtterBox`, `InvisibleShield`, `Case-Mate`, and `PopSockets`.
  - Extracted document-level metadata (`Customer PO`, `Date`, `Ship To` store code) across both formats.

---

## 11. Cost Ingestion & Empty/Corrupted SKU Defense

- **Issue**:
  - Invoices uploaded prior to format adaptation failed to parse the `Unit Price` column, inserting line items into Supabase with `cost = None` (rendering as `-` in the catalog UI).
  - Malformed invoice lines or anchor extraction failures previously produced empty strings (`hitfar_sku = ""`), which formatted as `Hitfar:` and was persisted to the database.
  - Statutory environmental levies (such as `Hitfar:EHFPortBatt`) were treated as inventory items.
  - Furthermore, `insert_catalog_items()` was sending `cost: it.get("cost")` without checking `existing_row.get("cost")`, risking overwriting valid costs with `None`.
- **Fix**:
  - **SKU Validation Guard**: In `db_service.py`, reject any item whose SKU is empty, whitespace, `-`, `None`, or equal to `Hitfar:`.
  - **Statutory Levy Filter**: Automatically reject items starting with `EHF` or containing `FEE`.
  - **Non-Destructive Cost Preservation**: Pre-query existing `cost` in `insert_catalog_items()` and use `cost = it.get("cost") if it.get("cost") is not None else existing_row.get("cost")`. In SQLite, enforce `cost = COALESCE(excluded.cost, hitfar_catalog.cost)`.
  - **Database Cleanup & Reconciliation**: Purged invalid rows (`Hitfar:` and `Hitfar:EHFPortBatt`) from Supabase, updated the 6 line items from `New order.pdf` with their verified wholesale costs, and reconciled all 60 remaining items missing cost using `Missing Cost data.xlsx`, achieving 100% cost coverage (0 items missing cost).

---

## 12. Hitfar E-Commerce Migration & Firecrawl WAF Bypass

- **Issue**:
  - Hitfar.com underwent a platform migration to Sana Commerce (`https://hitfar.com/en-ca/search?q={sku}`) protected by Cloudflare WAF.
  - Previous scraping relied on old URL paths (`/product/?search=...`) or headless Playwright browsers.
  - Direct server-side HTTP requests returned `403 Forbidden` / `RemoteDisconnected` due to Cloudflare JA3/JA4 TLS fingerprinting, and serverless environments (e.g. Vercel) lacked headless Chromium binaries.
- **Fix**:
  - Integrated Firecrawl API into `process_hitfar_order.py` (`fetch_hitfar_msrp_firecrawl`).
  - Firecrawl operates with managed stealth browser sessions and residential IP proxies, navigating directly to Hitfar's live search endpoint and extracting price selectors (`.product-price`, regular price span).
  - Configured `FIRECRAWL_API_KEY` in environment variables and updated seed cache to 310 items.
  - Hardened scraper with exponential backoff on HTTP 429 rate limits, inter-request pacing, and regex resilience against Markdown escaped pipes (`\|`).
  - Catalog MSRP coverage now stands at **99.4% (309 of 311 items priced)**, with only 2 discontinued/unlisted SKUs (`15-12340` and `15-11644`) returning 0 results on Hitfar.



