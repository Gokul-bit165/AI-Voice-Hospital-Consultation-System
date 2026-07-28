import os
import json
import re
import sys
import pandas as pd

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

def clean_medicine_name(raw_name: str) -> str:
    if not raw_name:
        return ""
    
    cleaned = raw_name.strip(" '\"*\t\r\n`~")
    # Remove leading non-word characters
    cleaned = re.sub(r'^[^\w\s]+\s*', '', cleaned)
    
    # Remove leading serial/item numbers (e.g., "104 ANEMOL 100ML" -> "ANEMOL 100ML", "1134 NORAD..." -> "NORAD...")
    cleaned = re.sub(r'^\d{1,5}\s+([A-Za-z])', r'\1', cleaned)
    
    # Remove trailing price/quantity/tax columns concatenated in OCR tables (e.g., "INJ 21.6000 63.1000 5.00" -> "INJ")
    cleaned = re.sub(r'\s+\d+(\.\d+)?\s+\d+(\.\d+)?(\s+\d+(\.\d+)?)?$', '', cleaned)
    # Also clean single trailing floating points like "120.7500 359.8sOO 5 5.00" if mostly numbers
    
    # Remove excessive internal spaces
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned

def extract_and_update_medicines():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    excel_path = os.path.join(base_dir, "..", "..", "pharmacy_final.xlsx")
    json_path = os.path.join(base_dir, "medicines.json")

    if not os.path.exists(excel_path):
        print(f"Error: Excel file not found at {excel_path}")
        return

    print(f"Loading Excel file from: {excel_path}")
    xl = pd.ExcelFile(excel_path)
    sheet_count_total = len(xl.sheet_names)

    # Initial core medicines
    existing_meds = set()
    if os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                existing_meds = {clean_medicine_name(m) for m in loaded if clean_medicine_name(m)}
        except Exception as e:
            print(f"Warning loading medicines.json: {e}")

    extracted_meds = set()
    header_keywords = {
        "item name", "item_name", "medicine name", "drug name", "name", 
        "description", "particulars", "item description", "col2", "column 2", 
        "nan", "none", "null", "item", "product name", "sl no", "sl.no", "s.no", "sno",
        "category", "unit", "price", "mrp", "batch", "expiry", "table", "rate", "amount"
    }

    processed_sheets = 0

    for sheet_name in xl.sheet_names:
        df = xl.parse(sheet_name, header=None)
        if df.empty or df.shape[1] < 2:
            continue

        processed_sheets += 1

        for row_idx in range(df.shape[0]):
            for col_idx in [1, 0, 2]:
                if col_idx >= df.shape[1]:
                    continue
                val = df.iloc[row_idx, col_idx]
                if pd.isna(val):
                    continue
                
                val_raw = str(val)
                val_clean = clean_medicine_name(val_raw)
                if not val_clean:
                    continue

                val_lower = val_clean.lower()
                if val_lower in header_keywords:
                    continue
                # Skip if purely numeric
                if re.match(r'^\d+(\.\d+)?$', val_clean):
                    continue
                # Skip timestamps/dates
                if re.match(r'^\d{2}/\d{2}/\d{4}$', val_clean) or "00:00:00" in val_clean:
                    continue
                # Must contain letters
                if not re.search(r'[a-zA-Z]', val_clean):
                    continue
                if len(val_clean) < 3:
                    continue

                extracted_meds.add(val_clean)
                break

    print(f"Processed {processed_sheets} non-empty sheets across all tabs.")
    print(f"Extracted {len(extracted_meds)} unique cleaned medicine items from Excel.")
    
    # Merge existing + extracted
    combined_meds = sorted(list(existing_meds.union(extracted_meds)))
    print(f"Total merged medicines count: {len(combined_meds)}")
    
    print("\nSample clean extracted medicines:")
    for m in combined_meds[:30]:
        print(" -", m)

    # Save to medicines.json
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(combined_meds, f, indent=2, ensure_ascii=False)
    print(f"\nSuccessfully saved updated medicine dataset ({len(combined_meds)} items) to {json_path}")

if __name__ == "__main__":
    extract_and_update_medicines()
