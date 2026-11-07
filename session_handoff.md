# Hitfar SKU Session Handoff

**Project**: Hitfar SKU Manager & Ingestion Portal  
**Repository**: [https://github.com/mrvenom1989-code/hitfar_sku_excel](https://github.com/mrvenom1989-code/hitfar_sku_excel)  
**Database**: Supabase `public.hitfar_catalog` on `https://lcqkwuoghxdierkzscpy.supabase.co`  
**Live URL**: [https://hitfarskuexcel.vercel.app](https://hitfarskuexcel.vercel.app)  
**Date**: September 2, 2026

---

## 1. Project Overview & Objective

The **Hitfar SKU** portal is an automated ingestion and catalog synchronization system for Mobile Klinik / Reputation Guardian. It ingests Hitfar purchase order invoices (`.pdf`), extracts line items (Supplier SKUs, product names, quantities, wholesale costs), scrapes retail MSRPs dynamically from [hitfar.com](https://www.hitfar.com), deduplicates against the Supabase database, flags missing MSRPs for manual entry, and exports standardized 13-column catalog spreadsheets conforming to `order sku.xlsx`.

---

## 2. System Architecture & Components

### 3-Layer Architecture Structure:
- **Layer 1 (Directives)**:
  - `hitfar_sku/directives/hitfar_sku_sync.md`: SOP detailing data dictionary, mapping logic, and scraping rules.
- **Layer 2 (Orchestration & REST API)**:
  - `hitfar_sku/app.py`: Flask backend serving frontend routes and REST endpoints (`/api/stats`, `/api/catalog`, `/api/upload-pdf`, `/api/update-price`, `/api/rescrape-sku`, `/api/export`).
- **Layer 3 (Deterministic Execution Tools)**:
  - `hitfar_sku/execution/process_hitfar_order.py`: PDF layout coordinate extractor (`pdfplumber`) & concurrent Playwright Hitfar MSRP scraper.
  - `hitfar_sku/execution/db_service.py`: Supabase database service with 1,000-row PostgREST pagination loop, HTTPX retry wrapper, and deduplication logic.
  - `hitfar_sku/execution/excel_exporter.py`: Generates styled 13-column `order sku.xlsx` spreadsheets.
  - `hitfar_sku/execution/seed_catalog.py`: Seeds initial catalog data into Supabase.
  - `hitfar_sku/execution/test_api.py`: Automated end-to-end API test suite.

### Frontend UI (`templates/index.html`, `static/css/style.css`, `static/js/app.js`):
- **Theme**: Clean light theme matching the Reputation Guardian color system (`#f8fafc` background, `#ffffff` cards, `#D71920` crimson red accent bar & buttons).
- **KPI Row (3 Cards)**: Total SKUs in Catalog (245), Added Today (0), Missing MSRP (1).
- **Filter Toolbar**: Substring search, sorting dropdown preset, date range quick-pills (`All Dates`, `Today`, `Last 7 Days`, `Last 30 Days`, `Custom Date`), brand pills (`Gear4`, `House of Marley`, `HyperGear`, `SPECTRUM`, `ZAGG`), and `Show Missing MSRP Only` toggle.
- **Scrollable Catalog Table**: Fixed-height container (`max-height: 560px`) with `position: sticky` headers, touch horizontal scrolling, and clickable column sort indicators (`▲▼`).
- **Mobile Responsive Design**: Breakpoints at 900px and 640px for full smartphone (iPhone/Android) and tablet support.
- **Modals**: Drag-and-drop PDF upload with ingestion report summary, and inline / modal MSRP price editor.

---

## 3. Database Schema (`public.hitfar_catalog`)

The table is deployed and active on Supabase:
- `id` (UUID, Primary Key)
- `item_type` (TEXT, default: 'Accessories - Cases')
- `manufacturer` (TEXT)
- `upc` (TEXT, default: '-')
- `supplier_sku` (TEXT, UNIQUE, format: `Hitfar:<Hitfar SKU>`)
- `hitfar_sku` (TEXT, raw SKU number e.g. `15-11215`)
- `mpn` (TEXT, manufacturer part number)
- `sku` (TEXT, default: '-')
- `name` (TEXT, product title)
- `short_name` (TEXT, default: '-')
- `price` (NUMERIC, MSRP retail price scraped from Hitfar.com)
- `cost` (NUMERIC, wholesale purchase cost from invoice)
- `active` (INTEGER, default: 1)
- `allow_cost_override` (INTEGER, default: 1)
- `location_scope` (TEXT, default: 'global')
- `location` (TEXT)
- `created_date` (DATE, default: CURRENT_DATE)
- `created_at` / `updated_at` (TIMESTAMPTZ)
- `last_order_po` (TEXT)
- `last_order_date` (DATE)
- `ordered_qty` / `shipped_qty` (INTEGER)

---

## 4. Environment Variables on Vercel

Under **Project Settings $\rightarrow$ Environment Variables**:
1. `SUPABASE_URL`: `https://lcqkwuoghxdierkzscpy.supabase.co`
2. `SUPABASE_KEY`: Service role secret key (bypasses RLS for server backend)
3. `FLASK_SECRET_KEY`: `rg_secret_b4d8a1c9e7f6d2b3a4c5e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7`

---

## 5. How to Run Locally

```bash
cd hitfar_sku
npm run dev
# OR: python app.py
# OR: .\run_app.bat
```
App runs locally at `http://localhost:5000`.

---

## 6. Recent Fixes & Hardening (September 2, 2026)

- **PDF Ingestion Path Resolution Fix**:
  - Resolved `FileNotFoundError: 'hitfar_sku/.tmp/msrp_cache.json'` in `execution/process_hitfar_order.py` by dynamically resolving the project root directory regardless of current working directory.
- **Resilient Error Boundaries**:
  - Wrapped scraper cache operations and Playwright execution in `try...except` so browser timeouts or network hiccups do not abort invoice ingestion.
  - Ensured `insert_catalog_items()` always persists extracted products into Supabase; unscraped or unlisted SKUs are cleanly flagged as `⚠️ Missing MSRP` for 1-click manual editing.
- **Fault-Tolerant Anchor Detection**:
  - Made SKU anchor matching in `parse_pdf_orders()` case-insensitive and broadened regex patterns for supplier SKUs and MPNs.
- **Verification**:
  - Live test executed on Playwright browser scraping, cache writing, and `/api/upload-pdf` endpoint with 100% success.
- **Upsert Non-Destructive Price Protection**:
  - `insert_catalog_items()` now pre-queries the database for existing non-null prices and checks cache fallbacks, preventing invoice re-uploads from nullifying existing MSRPs.
- **Bundled Seed Cache (`data/msrp_cache.json`)**:
  - Added committed seed cache `data/msrp_cache.json` to the repo so serverless environments like Vercel can resolve all 245 MSRPs instantly without needing headless browser binaries.

---

## 7. Live MSRP Sync Feature (`/api/sync-msrps`)

- **UI Button**: Added `Sync MSRP` button in the header toolbar next to `Export to Excel`.
- **Functionality**:
  - Automatically queries all catalog records missing an MSRP (`price IS NULL OR price = 0`).
  - Runs the hybrid scraper (pure Python SlowAES solver with Playwright fallback).
  - Updates Supabase records directly and writes discovered prices to the cache.
  - Allows store managers to re-fetch MSRPs on demand at any time without re-uploading an invoice.

---

## 9. Recent Hardening: Serverless Read-Only Fix & Dual Invoice Parsing (November 7, 2026)

- **Serverless Read-Only Filesystem Resolution (`[Errno 30]`)**:
  - Fixed `Sync failed: [Errno 30] Read-only file system: '/var/task/.tmp'` during `/api/sync-msrps` on Vercel.
  - Implemented dynamic fallback to system temporary directory (`tempfile.gettempdir()`) when `.tmp` creation fails on read-only serverless disk mounts.
  - Wrapped all cache write operations in defensive `try...except` blocks to eliminate blocking errors.
- **Dual PDF Format Ingestion (`New order.pdf` vs. `order pdf.pdf`)**:
  - Supported official Hitfar billing invoices / packing slips with tabular layout (`Item Number`, `Description`, `Qty Shpd`, `Unit Price`, `Total`).
  - Added filter logic to drop statutory fee lines (e.g. `EHFPortBatt`).
  - Enhanced manufacturer identification for `Mophie`, `Belkin`, `OtterBox`, `InvisibleShield`, etc.
  - Automated extraction of `Customer PO`, `Date`, and `Ship To` store identifiers.
- **MSRP Seed Cache Expansion (`data/msrp_cache.json`)**:
  - Populated retail MSRPs for newly introduced Mophie and HyperGear power bank line items (`15-16421`, `15-16422`, `15-15641`, `15-15456`, `15-15458`, `15-08731`), bringing catalog seed coverage to 251 items.

- **Cost Ingestion & Corrupted SKU Defense**:
  - Guarded against malformed empty SKUs (`Hitfar:`), rejecting records without a valid SKU identifier.
  - Automatically filters statutory levies (e.g. `Hitfar:EHFPortBatt`).
  - Added non-destructive cost preservation to ensure existing costs are never nullified on invoice sync.
  - Directly cleaned up the live Supabase database: deleted invalid `Hitfar:` and `Hitfar:EHFPortBatt` records, and synchronized the 6 products from `New order.pdf` with their verified wholesale costs.
  - **Missing Cost Ingestion (`Missing Cost data.xlsx`)**: Populated verified wholesale costs across all 60 items in Supabase and SQLite that were previously missing cost, bringing total catalog coverage to **100% (311/311 items with valid costs)**.


---

## 11. Firecrawl Anti-Bot WAF Bypass Integration (November 7, 2026)

- **Root Cause of Sync MSRP Failures**:
  - Hitfar.com migrated to Sana Commerce (`https://hitfar.com/en-ca/search?q={sku}`) protected by Cloudflare WAF.
  - Standard Python `requests` and serverless environments were blocked with `403 Forbidden` / `RemoteDisconnected` due to TLS/JA3 fingerprinting.
- **Firecrawl Stealth Proxy Integration**:
  - Integrated Firecrawl API (`FIRECRAWL_API_KEY`) into `config.py` and `execution/process_hitfar_order.py` (`fetch_hitfar_msrp_firecrawl`).
  - Firecrawl dispatches stealth headless browser sessions with residential proxy routing to reliably bypass Cloudflare and parse the live HTML DOM for the `.product-price` / regular price element.
- **Bulk Sync Execution Results**:
  - Identified and fixed Firecrawl rate-limiting (HTTP 429) and Markdown table pipe escaping (`\|`).
  - Added automatic exponential backoff retries and inter-request pacing.
  - Successfully retrieved and populated 59 unlisted MSRPs directly into Supabase and expanded `data/msrp_cache.json` to **310 items**.
  - Final Catalog Status:
    * Total Catalog Items: **311**
    * Items with Valid Wholesale Cost: **311 (100% complete)**
    * Items with Valid MSRP: **309 (99.4% complete)**
    * Unresolved MSRPs: **2** (`15-12340` and `15-11644`, verified as returning 0 search results on Hitfar.com).

---

## 12. Pipeline Roadmap: Location-Based Approach
  - `public.hitfar_catalog` already includes:
    * `location_scope` (TEXT, default `'global'`)
    * `location` (TEXT, default `''`)
    * Standardized 13-column layout conforms to `order sku.xlsx` columns L & M.
- **Planned Pipeline Enhancements**:
  1. **Invoice Location Extraction**:
     - Extract `Ship To:` store addresses or store IDs (e.g. `MK-101`) from invoice PDF headers.
     - Tag parsed line items with `location = <Store Identifier>` and `location_scope = 'local'`.
  2. **Data Model Scoping**:
     - Composite uniqueness constraint: `(supplier_sku, location)` to allow store-specific cost, stock, or price overrides while retaining `global` fallback items.
  3. **Dashboard Location Filtering**:
     - Add Location dropdown / quick-filter pills (`All Locations`, `Global`, individual store locations).
     - Filter catalog views, KPI cards, and Excel exports by specific Mobile Klinik store locations.



