import os
import sys
from typing import Optional, List, Dict, Any
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
load_dotenv()
sys.path.append(os.path.abspath('.'))
import re
import time
import json
import pdfplumber
import openpyxl
from openpyxl.styles import Font
from playwright.sync_api import sync_playwright

def detect_manufacturer(name):
    n_upper = name.upper()
    if "HYPERGEAR" in n_upper:
        return "HyperGear"
    elif "MOPHIE" in n_upper:
        return "Mophie"
    elif "HOUSE OF MARLEY" in n_upper or "MARLEY" in n_upper:
        return "House of Marley"
    elif "ZAGG" in n_upper:
        return "ZAGG"
    elif "GEAR4" in n_upper or "GEAR 4" in n_upper:
        return "Gear4"
    elif "SPECTRUM" in n_upper:
        return "SPECTRUM"
    elif "BLU ELEMENT" in n_upper:
        return "Blu Element"
    elif "BELKIN" in n_upper:
        return "Belkin"
    elif "OTTERBOX" in n_upper or "OTTER BOX" in n_upper:
        return "OtterBox"
    elif "INVISIBLESHIELD" in n_upper:
        return "InvisibleShield"
    elif "CASE-MATE" in n_upper or "CASE MATE" in n_upper:
        return "Case-Mate"
    elif "POPSOCKETS" in n_upper or "POP SOCKET" in n_upper:
        return "PopSockets"
    return "Other"

def parse_pdf_orders(pdf_path):
    """
    Dual-format parser supporting:
    1. Hitfar Web Order Confirmation (e.g. 'order pdf.pdf')
    2. Hitfar Official Invoice / Packing Slip (e.g. 'New order.pdf')
    """
    all_products = []
    
    with pdfplumber.open(pdf_path) as pdf:
        first_page_text = pdf.pages[0].extract_text() or ""
        is_invoice_format = "Item Number" in first_page_text and ("Qty Shpd" in first_page_text or "Unit Price" in first_page_text)
        
        # Extract invoice metadata if present
        doc_po = ""
        doc_date = ""
        doc_location = ""
        
        # Check for PO
        lines = [l.strip() for l in first_page_text.split('\n') if l.strip()]
        for idx, l in enumerate(lines):
            if "Customer PO" in l and idx + 1 < len(lines):
                val_line = lines[idx + 1]
                m = re.search(r'^[A-Za-z0-9_\-]+\s+(.+?)(?=\s+[A-Z][a-z]+\s+[A-Z][a-z]+\s+(?:PUROLATOR|UPS|FEDEX|Ground|Air)|$)', val_line)
                if m:
                    doc_po = m.group(1).strip()
                break
                
        if not doc_po:
            po_m2 = re.search(r'PO Number\s+([A-Za-z0-9_\-]+)', first_page_text, re.I)
            if po_m2:
                doc_po = po_m2.group(1).strip()
            else:
                inv_m = re.search(r'Document Number\s*(?:Invoice)?\s*(\d+)', first_page_text, re.I)
                if inv_m:
                    doc_po = f"INV-{inv_m.group(1).strip()}"
                    
        # Check for Date
        date_m = re.search(r'Date\s+(\d{1,2}/\d{1,2}/\d{4})', first_page_text)
        if date_m:
            raw_d = date_m.group(1)
            parts = raw_d.split('/')
            if len(parts) == 3:
                doc_date = f"{parts[2]}-{int(parts[0]):02d}-{int(parts[1]):02d}"
        else:
            date_m2 = re.search(r'Order Date\s+(\d{1,2}/\d{1,2}/\d{4})', first_page_text)
            if date_m2:
                raw_d = date_m2.group(1)
                parts = raw_d.split('/')
                if len(parts) == 3:
                    doc_date = f"{parts[2]}-{int(parts[0]):02d}-{int(parts[1]):02d}"
                    
        # Check for Location / Store ID
        loc_m = re.search(r'Ship To:\s*([A-Za-z0-9_\-]+)', first_page_text, re.I)
        if loc_m:
            doc_location = loc_m.group(1).strip()
        else:
            loc_m2 = re.search(r'Shipping Address\s+([A-Za-z0-9_\-]+)', first_page_text, re.I)
            if loc_m2:
                doc_location = loc_m2.group(1).strip()

        if is_invoice_format:
            # Format 2: Hitfar Official Invoice
            for page_idx, page in enumerate(pdf.pages, 1):
                words = page.extract_words()
                
                # Dynamic header detection:
                # Page 1 has "Item Number | Description | Qty | Unit Price" around y ~ 302.
                # Page 2+ repeats the Document/Bill-To/Ship-To/PO header block down to y ~ 290
                # before line items resume at y ~ 300 (without repeating "Item Number").
                item_hdr_words = [w for w in words if w['text'] == 'Item' and w['x0'] < 100 and 150 <= w['top'] <= 400]
                matched_hdr_bottoms = []
                for iw in item_hdr_words:
                    if any(w['text'] == 'Number' and abs(w['top'] - iw['top']) <= 5 for w in words):
                        matched_hdr_bottoms.append(iw['bottom'])
                if matched_hdr_bottoms:
                    table_top = max(matched_hdr_bottoms) + 2
                else:
                    # Fallback on Page 2+: start strictly below the Customer Code / PO / Terms row
                    po_bar = [w for w in words if w['text'] in ('Terms', 'PUROLATOR', 'VISA/MC') and 250 <= w['top'] <= 310]
                    table_top = (max(w['bottom'] for w in po_bar) + 4) if po_bar else 295

                # Footer detection (Discrepancies, Subtotal, Freight, GST, Total, or Page footer)
                footer_words = [w for w in words if any(k in w['text'] for k in ['Discrepancies', 'Sub', 'Freight', 'GST', 'Total', 'Page ']) and w['top'] > table_top + 30]
                table_bottom = min(w['top'] for w in footer_words) if footer_words else page.height - 40

                table_words = [w for w in words if table_top <= w['top'] <= table_bottom]
                reserved_words = {'page', 'item', 'number', 'description', 'qty', 'unit', 'price', 'total', 'customer', 'shpd'}
                item_number_words = [
                    w for w in table_words
                    if w['x0'] < 100
                    and len(w['text']) >= 5
                    and w['text'].lower() not in reserved_words
                    and re.match(r'^\d{2}-\d{5}$', w['text'])
                ]
                item_number_words = sorted(item_number_words, key=lambda w: w['top'])
                
                for idx, item_w in enumerate(item_number_words):
                    sku_text = item_w['text'].strip()
                    
                    # Exclude fees / non-product items (e.g. EHFPortBatt, freight)
                    if sku_text.upper().startswith("EHF") or "FEE" in sku_text.upper():
                        continue
                        
                    top_y = item_w['top'] - 4
                    if idx + 1 < len(item_number_words):
                        bottom_y = item_number_words[idx + 1]['top'] - 2
                    else:
                        bottom_y = table_bottom
                        
                    row_words = [w for w in table_words if top_y <= w['top'] < bottom_y]
                    
                    desc_words = [w for w in row_words if 180 <= w['x0'] < 430]
                    desc_words = sorted(desc_words, key=lambda w: (round(w['top'] / 5) * 5, w['x0']))
                    desc = " ".join(w['text'] for w in desc_words).strip()
                    
                    qty_words = [w for w in row_words if 430 <= w['x0'] < 485]
                    qty_m = re.search(r'(\d+)', " ".join(w['text'] for w in qty_words))
                    shipped_qty = int(qty_m.group(1)) if qty_m else 1
                    
                    price_words = [w for w in row_words if 485 <= w['x0'] < 545]
                    price_m = re.search(r'\$?(\d+\.\d{2})', " ".join(w['text'] for w in price_words))
                    cost = float(price_m.group(1)) if price_m else None
                    
                    all_products.append({
                        "page": page_idx,
                        "name": desc,
                        "hitfar_sku": sku_text,
                        "mpn": "",
                        "ordered_qty": shipped_qty,
                        "cost": cost,
                        "shipped_qty": shipped_qty,
                        "backorder_qty": 0,
                        "manufacturer": detect_manufacturer(desc),
                        "last_order_po": doc_po,
                        "last_order_date": doc_date,
                        "location": doc_location
                    })
        else:
            # Format 1: Hitfar Web Order Confirmation
            for page_idx, page in enumerate(pdf.pages, 1):
                words = page.extract_words()
                
                sku_anchors = []
                for i, w in enumerate(words):
                    w_txt = w['text'].lower()
                    if 'hitfar' in w_txt and i + 1 < len(words) and 'sku' in words[i+1]['text'].lower():
                        sku_anchors.append(w)
                    elif 'hitfar' in w_txt and 'sku' in w_txt:
                        sku_anchors.append(w)
                        
                sku_anchors = sorted(sku_anchors, key=lambda x: x['top'])
                
                for a_idx, anchor in enumerate(sku_anchors):
                    if a_idx == 0:
                        header_words = [w for w in words if w['text'] in ['Product', 'Price', 'Quantity'] and w['top'] < anchor['top']]
                        min_y = max(w['bottom'] for w in header_words) if header_words else 0
                    else:
                        min_y = sku_anchors[a_idx - 1]['bottom'] + 5
                        
                    if a_idx + 1 < len(sku_anchors):
                        max_y = sku_anchors[a_idx + 1]['top'] - 15
                    else:
                        subtotal_words = [w for w in words if 'Subtotal' in w['text'] or 'Total $' in w['text'] or 'Notes' in w['text'] or 'Page' in w['text']]
                        valid_sub = [w['top'] for w in subtotal_words if w['top'] > anchor['bottom']]
                        max_y = min(valid_sub) if valid_sub else page.height
                        
                    item_words = [w for w in words if min_y <= w['top'] <= max(max_y, anchor['bottom'] + 15)]
                    
                    name_words = [w for w in item_words if w['x1'] <= 305 and w['bottom'] <= anchor['top'] + 2]
                    name = " ".join([w['text'] for w in sorted(name_words, key=lambda x: (x['top'], x['x0']))]).strip()
                    
                    sku_line_words = [w for w in item_words if w['x1'] <= 305 and abs(w['top'] - anchor['top']) < 8]
                    sku_line_text = " ".join([w['text'] for w in sorted(sku_line_words, key=lambda x: (x['top'], x['x0']))])
                    
                    sku_m = re.search(r'Hitfar\s*SKU:\s*([^\s|]+)', sku_line_text, re.I)
                    hitfar_sku = sku_m.group(1) if sku_m else ""
                    if not hitfar_sku:
                        sku_m = re.search(r'SKU:\s*([0-9A-Za-z\-_]+)', sku_line_text, re.I)
                        hitfar_sku = sku_m.group(1) if sku_m else ""
                    
                    mpn_m = re.search(r'MPN:\s*([^\s]+)', sku_line_text, re.I)
                    mpn = mpn_m.group(1) if mpn_m else ""
                    
                    qty_words = [w for w in item_words if 305 < w['x0'] and w['x1'] <= 355]
                    qty_text = " ".join([w['text'] for w in sorted(qty_words, key=lambda x: (x['top'], x['x0']))])
                    qty_m = re.search(r'(\d+)\s*each', qty_text)
                    qty = int(qty_m.group(1)) if qty_m else None
                    
                    price_words = [w for w in item_words if 355 < w['x0'] and w['x1'] <= 405]
                    price_text = " ".join([w['text'] for w in sorted(price_words, key=lambda x: (x['top'], x['x0']))])
                    price_m = re.search(r'\$?(\d+\.\d{2})', price_text)
                    cost = float(price_m.group(1)) if price_m else None
                    
                    shipped_words = [w for w in item_words if 460 < w['x0'] and w['x1'] <= 515]
                    shipped_text = " ".join([w['text'] for w in sorted(shipped_words, key=lambda x: (x['top'], x['x0']))])
                    shipped_m = re.search(r'(\d+)', shipped_text)
                    shipped_qty = int(shipped_m.group(1)) if shipped_m else 0
                    
                    backorder_words = [w for w in item_words if 515 < w['x0']]
                    backorder_text = " ".join([w['text'] for w in sorted(backorder_words, key=lambda x: (x['top'], x['x0']))])
                    backorder_m = re.search(r'(\d+)', backorder_text)
                    backorder_qty = int(backorder_m.group(1)) if backorder_m else 0
                    
                    all_products.append({
                        "page": page_idx,
                        "name": name,
                        "hitfar_sku": hitfar_sku,
                        "mpn": mpn,
                        "ordered_qty": qty,
                        "cost": cost,
                        "shipped_qty": shipped_qty,
                        "backorder_qty": backorder_qty,
                        "manufacturer": detect_manufacturer(name),
                        "last_order_po": doc_po,
                        "last_order_date": doc_date,
                        "location": doc_location
                    })
                    
    return all_products

def fetch_hitfar_msrp_firecrawl(sku: str) -> Optional[float]:
    """
    Serverless-friendly scraper that uses Firecrawl API to bypass Hitfar's
    Cloudflare, Sana Commerce redirect, and anti-bot challenges.
    Includes rate-limit (HTTP 429) backoff retries.
    """
    api_key = os.environ.get("FIRECRAWL_API_KEY")
    if not api_key:
        return None
        
    import requests
    url = f"https://hitfar.com/en-ca/search?q={sku}"
    
    for attempt in range(3):
        try:
            r = requests.post(
                "https://api.firecrawl.dev/v1/scrape",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"url": url, "formats": ["markdown"], "waitFor": 2000},
                timeout=35
            )
            if r.status_code == 200:
                md = r.json().get("data", {}).get("markdown", "")
                # Look for MSRP near the SKU or anywhere on the product page
                m = re.search(rf"{sku}[\s\S]{{1,350}}?MSRP[:\s\\]*\$?(\d+\.\d{{2}})", md, re.I)
                if not m:
                    m = re.search(rf"MSRP[:\s\\]*\$?(\d+\.\d{{2}})[\s\S]{{1,350}}?{sku}", md, re.I)
                if not m:
                    m = re.search(r"MSRP[:\s\\]*\$?(\d+\.\d{2})", md, re.I)
                if m:
                    val = float(m.group(1))
                    print(f"  [Firecrawl Scraped] {sku} -> MSRP: ${val}")
                    return val
                return None
            elif r.status_code == 429:
                wait_time = (attempt + 1) * 3
                print(f"  [FIRECRAWL 429 Rate Limit] Backing off {wait_time}s for {sku} (attempt {attempt+1}/3)...")
                time.sleep(wait_time)
            else:
                print(f"  [FIRECRAWL Error] Status {r.status_code} for {sku}: {r.text[:150]}")
                time.sleep(1)
        except Exception as e:
            print(f"  [FIRECRAWL Exception] Attempt {attempt+1} for {sku}: {e}")
            time.sleep(2)
            
    return None

def fetch_hitfar_msrp_http(sku, session=None):
    """
    Lightweight HTTP scraper with SlowAES challenge solver and Firecrawl API fallback.
    """
    # Try Firecrawl API first if key configured (bypasses Cloudflare WAF reliably)
    if os.environ.get("FIRECRAWL_API_KEY"):
        return fetch_hitfar_msrp_firecrawl(sku)

    import requests
    import binascii
    from bs4 import BeautifulSoup
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.backends import default_backend

    if session is None:
        session = requests.Session()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9"
    }

    url = f"https://www.hitfar.com/product/?search={sku}"
    try:
        r = session.get(url, headers=headers, timeout=15)

        # Solve SlowAES challenge if encountered
        if "aes.min.js" in r.text or "slowAES.decrypt" in r.text:
            vars_m = re.findall(r'toNumbers\(["\']([0-9a-fA-F]+)["\']\)', r.text)
            if len(vars_m) >= 3:
                a = binascii.unhexlify(vars_m[0])
                b = binascii.unhexlify(vars_m[1])
                c = binascii.unhexlify(vars_m[2])
                
                cipher = Cipher(algorithms.AES(a), modes.CBC(b), backend=default_backend())
                dec = cipher.decryptor()
                cookie_val = binascii.hexlify(dec.update(c) + dec.finalize()).decode()
                
                session.cookies.set("OCXS", cookie_val, domain=".hitfar.com", path="/")
                session.cookies.set("OCXS", cookie_val, domain="www.hitfar.com", path="/")
                
                loc_m = re.search(r'document\.location\.href\s*=\s*["\']([^"\']+)["\']', r.text)
                next_url = loc_m.group(1) if loc_m else url
                r = session.get(next_url, headers=headers, timeout=15)

        soup = BeautifulSoup(r.text, "html.parser")
        msrp_elem = soup.select_one(".msrp__code")
        if msrp_elem:
            t = msrp_elem.get_text(strip=True)
            m = re.search(r'\$?(\d+\.\d{2})', t)
            if m:
                return float(m.group(1))
                
        m = re.search(r'MSRP[:\s]*\$?(\d+\.\d{2})', r.text, re.I)
        if m:
            return float(m.group(1))
    except Exception as e:
        print(f"[HTTP SCRAPER] Error fetching {sku}: {e}")
        
    return None

def scrape_hitfar_msrp_batch(skus_to_scrape, max_concurrency=4):
    print(f"\n--- Starting Hitfar MSRP scraping for {len(skus_to_scrape)} unique SKUs ---")
    sku_price_map = {}
    
    # Check cache file if exists (checking bundled data/ first, then .tmp/)
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_cache_path = os.path.join(base_dir, "data", "msrp_cache.json")
    if os.path.exists(data_cache_path):
        try:
            with open(data_cache_path, "r", encoding="utf-8") as f:
                sku_price_map.update(json.load(f))
        except Exception as e:
            print(f"Note loading data cache: {e}")

    # Determine writable cache directory (prefer local .tmp for local dev, fallback to system temp for serverless)
    cache_path = None
    try:
        tmp_dir = os.path.join(base_dir, ".tmp")
        os.makedirs(tmp_dir, exist_ok=True)
        cache_path = os.path.join(tmp_dir, "msrp_cache.json")
    except OSError:
        import tempfile
        tmp_dir = tempfile.gettempdir()
        cache_path = os.path.join(tmp_dir, "hitfar_msrp_cache.json")

    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                sku_price_map.update(json.load(f))
        except Exception as e:
            print(f"Note loading tmp cache: {e}")
            
    print(f"Loaded {len(sku_price_map)} cached MSRP records.")
    missing_skus = [s for s in skus_to_scrape if s not in sku_price_map or sku_price_map[s] is None]
    print(f"SKUs needing scrape: {len(missing_skus)}")
    
    if not missing_skus:
        return sku_price_map
        
    # Phase 1: Pure Python HTTP scraper with SlowAES solver (works in serverless and locally)
    still_missing = []
    import requests
    http_session = requests.Session()
    for sku in missing_skus:
        msrp = fetch_hitfar_msrp_http(sku, session=http_session)
        if msrp is not None:
            print(f"  [HTTP Scraped] {sku} -> MSRP: ${msrp}")
            sku_price_map[sku] = msrp
        else:
            still_missing.append(sku)
        time.sleep(1)

    # Save progress to cache safely
    if cache_path:
        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(sku_price_map, f, indent=2)
        except Exception as e:
            print(f"Note saving cache: {e}")

    if not still_missing or os.environ.get("FIRECRAWL_API_KEY"):
        return sku_price_map

    # Phase 2: Headless Playwright fallback if available (local fallback when no Firecrawl key)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
            )
            
            # Warm up session
            page = context.new_page()
            print("Connecting to hitfar.com session...")
            try:
                page.goto("https://www.hitfar.com", timeout=30000)
                time.sleep(1)
            except Exception as e:
                print(f"Warm up navigation note: {e}")
            finally:
                try:
                    page.close()
                except Exception:
                    pass
            
            # Create worker pages
            workers = [context.new_page() for _ in range(min(max_concurrency, len(missing_skus)))]
            
            for idx in range(0, len(missing_skus), max_concurrency):
                batch = missing_skus[idx:idx + max_concurrency]
                print(f"Processing batch {idx+1}-{min(idx+len(batch), len(missing_skus))} / {len(missing_skus)}: {batch}")
                
                for w_idx, sku in enumerate(batch):
                    w_page = workers[w_idx]
                    url = f"https://www.hitfar.com/product/?search={sku}"
                    try:
                        w_page.goto(url, timeout=20000)
                    except Exception as e:
                        print(f"Error navigating {sku}: {e}")
                
                for w_idx, sku in enumerate(batch):
                    w_page = workers[w_idx]
                    try:
                        w_page.wait_for_selector(".product-item, .msrp__code, .no-products-found, .product-item__sku-value", timeout=5000)
                    except Exception:
                        pass
                    
                    msrp_val = None
                    try:
                        msrp_elem = w_page.query_selector(".msrp__code")
                        if msrp_elem:
                            t = msrp_elem.inner_text().strip()
                            m = re.search(r'\$?(\d+\.\d{2})', t)
                            if m:
                                msrp_val = float(m.group(1))
                        else:
                            content = w_page.content()
                            m = re.search(r'MSRP[:\s]*\$?(\d+\.\d{2})', content, re.I)
                            if m:
                                msrp_val = float(m.group(1))
                    except Exception as e:
                        print(f"Extraction error for {sku}: {e}")
                        
                    print(f"  [Scraped] {sku} -> MSRP: ${msrp_val}")
                    sku_price_map[sku] = msrp_val
                    
                # Periodically save cache safely
                if cache_path:
                    try:
                        with open(cache_path, "w", encoding="utf-8") as f:
                            json.dump(sku_price_map, f, indent=2)
                    except Exception as cache_save_err:
                        print(f"Cache write skipped: {cache_save_err}")
                    
            browser.close()
    except Exception as playwright_err:
        print(f"[PLAYWRIGHT SCRAPER ERROR] {playwright_err}")
        
    return sku_price_map

def populate_excel(products, sku_price_map, output_path="hitfar_sku/order sku.xlsx"):
    print(f"\n--- Writing {len(products)} products to Excel: {output_path} ---")
    
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    
    headers = [
        "Item Type",
        "Manufacturer",
        "UPC",
        "Supplier SKUs",
        "SKU",
        "Name",
        "Short Name",
        "Price",
        "Cost",
        "Active",
        "Allow Cost Override",
        "Location Scope",
        "Location"
    ]
    ws.append(headers)
    
    # Format header row
    header_font = Font(name="Calibri", size=11, bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(1, col_idx)
        cell.font = header_font
        
    for p in products:
        supplier_sku = f"Hitfar:{p['hitfar_sku']}"
        msrp = sku_price_map.get(p['hitfar_sku'])
        
        row_data = [
            "Accessories - Cases",          # Item Type
            p['manufacturer'],              # Manufacturer
            "-",                            # UPC
            supplier_sku,                   # Supplier SKUs (Col D)
            "-",                            # SKU (Col E)
            p['name'],                      # Name (Col F)
            "-",                            # Short Name (Col G)
            msrp if msrp is not None else "", # Price (MSRP) (Col H)
            p['cost'] if p['cost'] is not None else "", # Cost (Col I)
            1,                              # Active (Col J)
            1,                              # Allow Cost Override (Col K)
            "global",                       # Location Scope (Col L)
            ""                              # Location (Col M)
        ]
        ws.append(row_data)
        
    wb.save(output_path)
    print(f"Successfully saved Excel file with {len(products)} rows to {output_path}")

def run_pipeline():
    pdf_file = "hitfar_sku/order pdf.pdf"
    excel_file = "hitfar_sku/order sku.xlsx"
    
    # Step 1: Parse PDF
    products = parse_pdf_orders(pdf_file)
    print(f"Extracted {len(products)} products from PDF.")
    
    # Step 2: Unique SKUs
    unique_skus = list(dict.fromkeys([p['hitfar_sku'] for p in products if p['hitfar_sku']]))
    print(f"Unique SKUs to check: {len(unique_skus)}")
    
    # Step 3: Scrape MSRP from Hitfar
    sku_price_map = scrape_hitfar_msrp_batch(unique_skus, max_concurrency=6)
    
    # Step 4: Write to Excel
    populate_excel(products, sku_price_map, excel_file)
    
    # Verification summary
    found_prices = sum(1 for s in unique_skus if sku_price_map.get(s) is not None)
    print(f"\n================ SUMMARY ================")
    print(f"Total Products in Order: {len(products)}")
    print(f"Unique SKUs:             {len(unique_skus)}")
    print(f"MSRPs Found on Hitfar:   {found_prices} / {len(unique_skus)}")
    print(f"Excel File Updated:      {excel_file}")
    print(f"=========================================")

if __name__ == '__main__':
    run_pipeline()
