# Directive: Hitfar SKU Order Processor & Catalog Sync

## Goal
Extract order invoice data from Hitfar PDF purchase orders (`hitfar_sku/order pdf.pdf`), scrape the corresponding retail MSRPs from `www.hitfar.com` for each Hitfar SKU, and populate an inventory/catalog import spreadsheet (`hitfar_sku/order sku.xlsx`).

## Inputs
- **Order Invoice PDFs**:
  - Format 1: Hitfar Web Order Confirmation (`order pdf.pdf` - `ITEMS ORDERED`, `Hitfar SKU: ...`)
  - Format 2: Hitfar Official Invoice / Packing Slip (`New order.pdf` - `Item Number`, `Description`, `Qty Shpd`, `Unit Price`, `Total`)
- **Target Excel File**: `hitfar_sku/order sku.xlsx`

## Field Mapping Specifications

| Excel Column | Column Header | Value Source / Logic | Example Value |
| :--- | :--- | :--- | :--- |
| **A** | `Item Type` | Default category | `Accessories - Cases` |
| **B** | `Manufacturer` | Derived brand from product title (`Mophie`, `HyperGear`, `ZAGG`, `House of Marley`, `SPECTRUM`, `Gear4`, `Blu Element`, `Belkin`, `OtterBox`) | `Mophie` |
| **C** | `UPC` | Placeholder | `-` |
| **D** | `Supplier SKUs` | Hitfar SKU prefix + code from PDF | `Hitfar:15-16421` |
| **E** | `SKU` | Placeholder | `-` |
| **F** | `Name` | Full product name from PDF description | `Mophie 5,000 mAh Powerstation - Black` |
| **G** | `Short Name` | Placeholder | `-` |
| **H** | `Price` | MSRP scraped dynamically or resolved from bundled seed cache (`data/msrp_cache.json`) | `49.95` |
| **I** | `Cost` | Purchase cost per unit from PDF invoice | `9.94` |
| **J** | `Active` | Active flag | `1` |
| **K** | `Allow Cost Override` | Cost override flag | `1` |
| **L** | `Location Scope` | Scope | `global` |
| **M** | `Location` | Store ID extracted from `Ship To` (e.g. `MOB710-001`) | `MOB710-001` |

## Execution Tool
- Script: `hitfar_sku/execution/process_hitfar_order.py`
- Command: `python hitfar_sku/execution/process_hitfar_order.py`

## Architecture & Caching
- **Dual Format Ingestion**: Automatically detects invoice layout format (web order confirmation vs. official billing invoice) and ignores non-product fee items (e.g. `EHFPortBatt`).
- **Serverless-Safe Cache**: Bundled seed cache in `data/msrp_cache.json` with fallback to `tempfile.gettempdir()` for read-only serverless file systems (Vercel `/var/task`).
- **PDF Layout Extraction**: Uses `pdfplumber` bounding-box coordinates to accurately capture multi-line product titles and aligned prices.
