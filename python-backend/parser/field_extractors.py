"""
Regex and rule-based Legal Metrology field extractors for NetQ Check (Phase 10C).
Migrates the 10 mandatory declaration extractors from JavaScript to Python.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .noise_guard import (
    assess_declaration_value_quality,
    has_suspicious_clipped_onset,
    is_non_product_identity_line,
    is_non_price_identifier,
    safe_contextual_clean,
    safe_parse_float,
)

COMMODITY_KEYWORD_RE = re.compile(
    r"\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|jeera|turmeric|soya|chunks|juice|shampoo|toothpaste|detergent|iodised|evaporated|refined|commodity|kettle|toaster|mixer|charger|cable|bulb|speaker|bottle|container)\b",
    re.IGNORECASE,
)

RECOGNIZED_BRAND_RE = re.compile(
    r"\b(?:tata|amul|aashirvaad|fortune|parle|britannia|haldiram|nestle|dabur|patanjali|nutrela|dmart|d-mart|premia|itc|dettol|colgate|lifebuoy|surf\s*excel|freshglow|saffola|everest|catch|mdh|maggi|sunfeast|kissan)\b",
    re.IGNORECASE,
)


def extract_mrp(text: str) -> Dict[str, Any]:
    """
    Distinguish printed package MRP from online selling prices, barcodes, PIN codes,
    and unrelated numbers. Handles multi-line MRP, Indian currency formats, and
    multiple/ambiguous price-like candidates.
    """
    if not text or not isinstance(text, str) or not text.strip():
        return {
            "packageMRP": None,
            "onlineSellingPrice": None,
            "originalValue": None,
            "confidence": 0.0,
            "isAmbiguous": False,
            "notVisible": True,
            "uncertainCorrection": False,
            "remarks": "MRP not visible in provided image — upload back/side label image.",
        }

    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    cleaned_text = safe_contextual_clean(text)

    package_mrp_re = re.compile(
        r"(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price|max\.?\s*retail\s*price)"
        r"(?:\s*\(?\s*(?:incl\.?|inclusive)\s*(?:of\s*)?(?:all\s*|al\s*)?tax(?:es|e|s)?\s*\)?)?"
        r"\s*[:\-;|]?\s*"
        r"(?:\b(?:rs\.?|inr|re\.?)|₹|[?*=¥£€]|(?:[zZ2]\s+(?=\d+\s*\.\s*\d{2})))?"
        r"\s*([\d,]+(?:\s*\.\s*(?:\d{1,2}|[OoGgQq]{2}))?)(?!\d|\s*(?:%|percent|off))\b"
        r"(?:\s*\/-)?"
        r"(?:\s*\(?(?:incl\.?|inclusive)\s*(?:of\s*)?(?:all\s*|al\s*)?tax(?:es|e|s)?\)?)?",
        re.IGNORECASE,
    )
    ocr_variant_re = re.compile(
        r"\b(?:m\.?\s*a\.?\s*p\.?|m\.?\s*r\.?\s*f\.?)\s*[:\-;|]?\s*"
        r"(?:\b(?:rs\.?|inr|re\.?)|₹|[?*=¥£€zZ]|(?:2\s+(?=\d+\.\d{2})))\s*"
        r"([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b",
        re.IGNORECASE,
    )
    tax_clause_re = re.compile(
        r"(?:\b(?:rs\.?|inr)|₹|[?*=¥£€zZ])\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b"
        r"\s*(?:\/\-)?\s*\(?(?:incl\.?|inclusive)\s*(?:of\s*)?(?:al[l]?\s*)?(?:tax(?:es|e|s)?|tas[e]?|es)\)?",
        re.IGNORECASE,
    )
    trailing_mrp_re = re.compile(
        r"(?:\b(?:rs\.?|inr)|₹)\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b"
        r"\s*(?:\/\-)?\s*\(?\s*(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price)\s*\)?",
        re.IGNORECASE,
    )

    package_mrp: Optional[str] = None
    online_selling_price: Optional[str] = None
    original_value: Optional[str] = None
    confidence = 0.0
    is_ambiguous = False
    uncertain_correction = False

    def _clean_currency_digits(raw: str) -> tuple[str, bool]:
        compact = re.sub(r"\s+", "", raw or "")
        was_ocr_zero = False
        if re.search(r"\.[OoGgQq]{2}$", compact):
            compact = re.sub(r"\.[OoGgQq]{2}$", ".00", compact)
            was_ocr_zero = True
        elif re.match(r"^\d+,\d{2}$", compact):
            compact = compact.replace(",", ".")
        return compact, was_ocr_zero

    def _strip_parenthesized_usp(line_txt: str) -> str:
        # Parenthesized secondary currency is a rate/annotation, not the main price.
        line_txt = re.sub(r"\(\s*(?:rs\.?|₹|inr)\s*[\d., ]+[^)\n]*\)", "", line_txt, flags=re.IGNORECASE)
        return re.sub(
            r"\([^)]*(?:rs\.?|₹|inr|per|\/|\-)\s*[\d.]*\s*(?:per|\/|\-)?\s*(?:kg|g|gm|gms|ml|l|ltr|100\s*g|100\s*ml|9\b)[^)]*\)",
            "",
            line_txt,
            flags=re.IGNORECASE,
        )

    pkg_matches = (
        list(package_mrp_re.finditer(_strip_parenthesized_usp(cleaned_text)))
        or list(ocr_variant_re.finditer(_strip_parenthesized_usp(cleaned_text)))
        or list(tax_clause_re.finditer(_strip_parenthesized_usp(cleaned_text)))
        or list(trailing_mrp_re.finditer(_strip_parenthesized_usp(cleaned_text)))
    )

    # Check if multiple distinct MRP-like values appear on the same label
    distinct_pkg_amounts = set()
    valid_pkg_matches = []
    for m in pkg_matches:
        raw_d = m.group(1)
        norm_d, had_zero_fix = _clean_currency_digits(raw_d)
        val = safe_parse_float(norm_d)
        if val is not None and not is_non_price_identifier(norm_d, m.group(0)) and 0 < val < 100000:
            distinct_pkg_amounts.add(round(val, 2))
            valid_pkg_matches.append((m, norm_d, val, had_zero_fix))

    multi_line_match: Optional[Dict[str, Any]] = None
    if not valid_pkg_matches:
        for i, line in enumerate(lines):
            if re.search(r"(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price|max\.?\s*retail\s*price)\b", line, re.IGNORECASE):
                explicit_neighbors = list(range(i + 1, min(i + 25, len(lines)))) + [k for k in range(max(0, i - 4), i)]
                for require_currency in (True, False):
                    search_indices = explicit_neighbors if require_currency else list(range(i + 1, min(i + 4, len(lines))))
                    best_decimal_cand = None
                    first_cand = None
                    for j in search_indices:
                        cand_raw = lines[j]
                        cand = _strip_parenthesized_usp(cand_raw)
                        if re.match(r"^(?:usp|unit\s*sale\s*price)\b", cand_raw, re.IGNORECASE):
                            continue
                        if re.match(r"^(?:batch|lot|b\.?\s*no|\(?incl|\(?inclusive|usp|unit\s*sale\s*price|for\s*sale)", cand, re.IGNORECASE) and not re.search(
                            r"(?:rs\.?|₹|inr)\s*[\d,]+", cand, re.IGNORECASE
                        ):
                            continue
                        if require_currency:
                            pm = re.search(
                                r"(?:\b(?:rs\.?|inr|re\.?)|₹)\s*([\d,]+(?:\s*\.\s*(?:\d{1,2}|[OoGgQq]{2}))?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/\-)?",
                                cand,
                                re.IGNORECASE,
                            )
                        else:
                            if re.search(r"[\"'~]|\b(?:af|ef|gf|at|g|gm|gms|ml|kg|l)\b|\d+\s*[a-z]{1,2}\s*\(|2\d{5,}", cand, re.IGNORECASE):
                                continue
                            if not re.match(r"^\s*[\d,]+(?:\.\d{1,2})?(?:\s*\/\-)?\s*$", cand):
                                continue
                            pm = re.search(r"^\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/\-)?", cand, re.IGNORECASE)
                        if pm and pm.group(1):
                            raw_digits, had_zero_fix = _clean_currency_digits(pm.group(1))
                            if not is_non_price_identifier(raw_digits, cand) and not re.search(
                                r"\b(?:\d{1,2}[\/.\-]\d{2,4}|\d{1,2}%\s*off|discount|save|cal|kcal|g|ml|kg|l)\b",
                                cand,
                                re.IGNORECASE,
                            ):
                                parsed_val = safe_parse_float(raw_digits)
                                if parsed_val is not None and 0 < parsed_val < 100000:
                                    cand_obj = {
                                        "packageMRP": f"₹{raw_digits}",
                                        "originalValue": f"{line}\n{cand_raw}",
                                        "confidence": 0.78 if (had_zero_fix or j < i or not require_currency) else 0.90,
                                        "rawDigits": raw_digits,
                                        "uncertain": had_zero_fix or (j < i) or (not require_currency),
                                    }
                                    if re.search(r"\.\d{2}$", raw_digits) and not had_zero_fix:
                                        best_decimal_cand = cand_obj
                                        break
                                    if first_cand is None:
                                        first_cand = cand_obj
                    multi_line_match = best_decimal_cand or first_cand
                    if multi_line_match:
                        break
                if multi_line_match:
                    break

    is_ecommerce = bool(
        re.search(
            r"\b(?:blinkit|zepto|instamart|swiggy|bigbasket|jiomart|amazon|flipkart)\b|\bdeliver(?:y|ing)?\s+in\s+\d+\s*mins?\b|\badd\s+to\s+cart\b|\bview\s+cart\b|\bcheckout\b|\b\d{1,2}%\s*off\b|\bsave\s*(?:\b(?:rs\.?)|₹)",
            cleaned_text,
            re.IGNORECASE,
        )
    )

    standalone_re = re.compile(r"(?:\b(?:rs\.?|inr)|₹)\s*([\d,]+(?:\s*\.\s*(?:\d{1,2}|[OoGgQq]{2}))?)", re.IGNORECASE)
    standalone_matches: List[Dict[str, Any]] = []
    for line in lines:
        stripped_line = _strip_parenthesized_usp(line)
        if re.search(
            r"\b(?:unit\s*sale\s*price|usp)\b|(?:per|\/)\s*(?:kg|g|gm|gms|ml|l|ltr|litre|unit|pc|100\s*g|100\s*ml)\b",
            stripped_line,
            re.IGNORECASE,
        ):
            continue
        for m in standalone_re.finditer(stripped_line):
            num_str, had_zero_fix = _clean_currency_digits(m.group(1))
            if not is_non_price_identifier(num_str, stripped_line):
                parsed_num = safe_parse_float(num_str)
                if parsed_num is not None and 0 < parsed_num < 100000:
                    standalone_matches.append(
                        {"fullMatch": m.group(0), "amount": parsed_num, "normDigits": num_str, "lineText": line, "uncertain": had_zero_fix}
                    )

    if valid_pkg_matches:
        first_m, raw_digits, parsed_mrp_val, had_zero_fix = valid_pkg_matches[0]
        package_mrp = f"₹{raw_digits}"
        original_value = first_m.group(0).strip()
        is_single_digit = parsed_mrp_val < 10 and not re.search(r"\.\d{1,2}", raw_digits)
        if len(distinct_pkg_amounts) > 1:
            is_ambiguous = True
            confidence = 0.65
        elif is_single_digit:
            is_ambiguous = True
            confidence = 0.65
        else:
            confidence = 0.92

        if had_zero_fix or (re.search(r"l\d+", text, re.IGNORECASE) and package_mrp):
            uncertain_correction = True

        if is_ecommerce and standalone_matches:
            other = [m for m in standalone_matches if m["amount"] != parsed_mrp_val]
            if other:
                online_selling_price = f"₹{other[0]['amount']}"
    elif multi_line_match:
        package_mrp = multi_line_match["packageMRP"]
        original_value = multi_line_match["originalValue"]
        confidence = multi_line_match["confidence"]
        uncertain_correction = bool(multi_line_match.get("uncertain"))
        amt = safe_parse_float(multi_line_match.get("rawDigits"))
        if is_ecommerce and standalone_matches and amt is not None:
            other = [m for m in standalone_matches if m["amount"] != amt]
            if other:
                online_selling_price = f"₹{other[0]['amount']}"
    elif is_ecommerce and standalone_matches:
        online_selling_price = f"₹{standalone_matches[0]['amount']}"
        package_mrp = None
        confidence = 0.0
    elif standalone_matches and not is_ecommerce:
        unique_standalone_vals = {round(m["amount"], 2) for m in standalone_matches}
        if len(unique_standalone_vals) == 1:
            chosen = standalone_matches[0]
            package_mrp = f"₹{chosen['normDigits']}"
            is_ambiguous = True
            original_value = chosen["fullMatch"]
            uncertain_correction = bool(chosen.get("uncertain"))
            has_mrp_context = bool(re.search(r"\b(?:m\.?\s*r\.?\s*p|incl\.?\s*of\s*all\s*tax(?:es)?|u\.?\s*s\.?\s*p)\b", cleaned_text, re.IGNORECASE))
            confidence = 0.78 if has_mrp_context else 0.65
            if has_mrp_context and not uncertain_correction:
                is_ambiguous = False
        else:
            is_ambiguous = True
            confidence = 0.40

    not_visible = (package_mrp is None) and (not is_ambiguous)

    remarks = "Extracted from physical package label"
    if not_visible:
        remarks = (
            f"Online selling price {online_selling_price or ''} detected — verify printed MRP on back/side label"
            if is_ecommerce
            else "MRP not visible in provided image — upload back/side label image."
        )
    elif len(distinct_pkg_amounts) > 1:
        remarks = "Manual Verification Required — Multiple distinct MRP-like values detected."
    elif is_ambiguous and not package_mrp:
        remarks = "Manual Verification Required — Multiple prices detected without explicit MRP attribution."
    elif is_ambiguous and package_mrp:
        remarks = "Currency price detected without explicit MRP prefix or with ambiguous digits — verify printed MRP."
    elif online_selling_price:
        remarks = f"Package MRP: {package_mrp} (Online Selling Price: {online_selling_price})"

    return {
        "packageMRP": package_mrp,
        "onlineSellingPrice": online_selling_price,
        "originalValue": original_value,
        "confidence": confidence,
        "isAmbiguous": is_ambiguous,
        "notVisible": not_visible,
        "uncertainCorrection": uncertain_correction,
        "remarks": remarks,
    }


def extract_net_quantity(text: str) -> Dict[str, Any]:
    """Extract Net Quantity in standard SI units (g, kg, ml, L, pcs) with nutrition/lot guards."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0, "uncertainCorrection": False}

    cleaned_text = safe_contextual_clean(text)
    unit_pattern = r"(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit)"

    def normalize_unit(raw_u: str) -> str:
        u = raw_u.lower()
        if u in ("g", "gm", "gms", "gram", "grams"):
            return "g"
        if u in ("l", "ltr", "ltrs", "litre", "liter", "litres", "liters"):
            return "L"
        if u in ("ml", "kg", "mg"):
            return u
        if u in ("pcs", "pc", "pieces", "nos", "units", "unit", "n"):
            return "pcs"
        return u

    boundary = r"(?=℮|[^a-z0-9-]|-(?!\d)|$)"

    labeled_unit_pattern = r"(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit|n)"
    labeled_re = re.compile(
        rf"(?:net\s*(?:qty|quantity|wt\.?|weight|vol\.?|volume|content\.?)|n\.?\s*w\.?|quantity|weight|volume|qty)[:\-\.\|]?\s*(\d+(?:\.\d+)?)\s*{labeled_unit_pattern}{boundary}",
        re.IGNORECASE,
    )
    labeled_match = labeled_re.search(cleaned_text)
    if labeled_match and float(labeled_match.group(1)) > 0:
        unit = normalize_unit(labeled_match.group(2))
        if unit != "mg":
            return {
                "value": f"{labeled_match.group(1)} {unit}",
                "originalValue": labeled_match.group(0).strip(),
                "confidence": 0.95,
                "uncertainCorrection": False,
            }

    standalone_re = re.compile(rf"(\d+(?:\.\d+)?)\s*{unit_pattern}{boundary}", re.IGNORECASE)
    standalone_global_re = re.compile(rf"\b(\d+(?:\.\d+)?)\s*{unit_pattern}{boundary}", re.IGNORECASE)
    promo_breakdown_re = re.compile(
        rf"^\s*(?:net\s*(?:qty|quantity|wt\.?|weight)\s*[:\-]?\s*)?(\d+(?:\.\d+)?)\s*{unit_pattern}\s*\(\s*\d+",
        re.IGNORECASE,
    )
    noisy_dotmatrix_breakdown_re = re.compile(
        r"^\s*(\d+(?:\.\d+)?)\s*(?:[gae]f|at|[ga9]\s*\()\s*[2p][a-z0-9+]{2,}",
        re.IGNORECASE,
    )
    nutrition_or_rate_re = re.compile(
        r"\b(?:(?:per|por|p[eo]r)\s*100|(?:per|por|p[eo]r)\s*s[eo]rve|servings?|pack\s*:\s*\d+|energy|protein|carbohydrate|carbs|sugar|added\s*sugars?|fat|total\s*fat|saturated|trans|cholesterol|fibre|fiber|sodium|iodine|lodine|iodate|potassium|calcium|iron|magnesium|zinc|vitamin|kcal|mcg|µg|rda|nutritional?|approx(?:imate)?|unit\s*sale\s*price|usp)\b|(?:per|por|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l)\b|\[\s*\d{1,3}\s*\]|\(\s*%\s*\)",
        re.IGNORECASE,
    )

    is_direct = bool(
        re.match(
            r"^\s*(?:\b(?:net|qty|quantity|wt|volume)|[n\.\s]*w[\.\s]*)?[:\-\.]?\s*\d+(?:\.\d+)?\s*[a-zA-Z℮e\s\.\,\/\(\)\-]+\s*$",
            cleaned_text,
            re.IGNORECASE,
        )
    )
    has_pkg_context = is_direct or bool(
        re.search(
            r"\b(?:net\s*(?:qty|quantity|wt|weight|vol|volume|content)|m\.?\s*r\.?\s*p|maximum\s*retail|pkg|pack|packaging|mfg|best\s*before|use\s*by|fssai|salt|rice|oil|soap|sugar|atta|flour|tea|coffee|biscuit|jeera|turmeric|soya)\b",
            cleaned_text,
            re.IGNORECASE,
        )
    )

    if has_pkg_context:
        non_empty_lines = [ln.strip() for ln in cleaned_text.split("\n") if ln.strip()]
        for line in non_empty_lines:
            if nutrition_or_rate_re.search(line):
                continue
            if re.search(r"\b(?:extra|free)\b", line, re.IGNORECASE) and not re.search(r"\b(?:net\s*(?:qty|quantity|wt)|qty)\b", line, re.IGNORECASE):
                continue

            pbm = promo_breakdown_re.match(line)
            if pbm and float(pbm.group(1)) > 0:
                unit = normalize_unit(pbm.group(2))
                if unit != "mg":
                    return {
                        "value": f"{pbm.group(1)} {unit}",
                        "originalValue": line,
                        "confidence": 0.88,
                        "uncertainCorrection": False,
                    }

            if len(standalone_global_re.findall(line)) > 1:
                continue
            m = standalone_re.search(line)
            if m:
                num_val = float(m.group(1))
                if num_val <= 0:
                    continue
                unit = normalize_unit(m.group(2))
                if unit == "mg":
                    continue
                if unit == "g" and num_val < 50 and not re.search(r"\b(?:net|qty|quantity|wt|weight|content)\b", line, re.IGNORECASE):
                    continue
                if unit == "L" and re.search(r"\bL-\d+", line, re.IGNORECASE):
                    continue
                return {
                    "value": f"{m.group(1)} {unit}",
                    "originalValue": m.group(0).strip(),
                    "confidence": 0.85,
                    "uncertainCorrection": True,
                }

        # Guarded dot-matrix promo breakdown fallback ONLY in statutory package context (flagged NEEDS_REVIEW)
        for line in non_empty_lines:
            if nutrition_or_rate_re.search(line):
                continue
            ndm = noisy_dotmatrix_breakdown_re.match(line)
            if ndm and 50.0 <= float(ndm.group(1)) <= 5000.0:
                return {
                    "value": f"{ndm.group(1)} g",
                    "originalValue": line,
                    "confidence": 0.70,
                    "uncertainCorrection": True,
                }

    has_heading = bool(re.search(r"\bnet\s*(?:qty|quantity|wt|weight|vol|volume)\b", cleaned_text, re.IGNORECASE))
    return {
        "value": None,
        "originalValue": None,
        "confidence": 0.0,
        "uncertainCorrection": False,
        "notDetectedReason": (
            "NET QUANTITY label detected, but unit value could not be read clearly — enter manually."
            if has_heading
            else "Net Quantity not detected in provided image"
        ),
    }


MANUFACTURER_ADDRESS_RE = re.compile(r"\b(?:\d{3}\s?\d{3}|road|rd\.?|street|plot|sector|floor|block|estate|chambers|industrial|point|marg|nagar|district|dist\.?|village|p\.?o\.?|pin|mumbai|delhi|indore|bengal|pradesh|maharashtra|bangalore|bengaluru|kolkata|chennai|hyderabad|pune|manesar|rajkot|gujarat)\b", re.IGNORECASE)

def _clean_manufacturer_lead(text: str) -> str:
    return re.sub(r"^(?:(?:[\d.]+\s*%?|at|of|in|[a-z])\s*[,;|]\s*)+", "", text, flags=re.IGNORECASE).strip()

def extract_manufacturer(text: str) -> Dict[str, Any]:
    """Extract Manufacturer / Packer / Importer details with stop-line and suffix support."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0}

    mfg_re = re.compile(
        r"(?:(?:manufactured|mfd\.?|mfg\.?|marketed|mktd\.?|mkt\.?|packed|pkd\.?|imported|distributed|bottled|blended)"
        r"(?:\s*(?:&|and|\/|,)\s*(?:manufactured|mfd\.?|mfg\.?|marketed|mktd\.?|mkt\.?|packed|pkd\.?|imported|distributed|bottled|blended))*\s*(?:by|at)"
        r"|(?:mf[gqd]|mi[gq]|mit|mk[tdc])\.?\s*by(?=\s*[:\-]|\s+[A-Z])"
        r"|(?:manufacturer|packer|importer|factory(?:\s*address)?|regd\.?\s*(?:office|off\.?)))[:\-]?\s*([^\n]+(?:\r?\n+[^\n]+){0,3})",
        re.IGNORECASE,
    )
    stop_line_re = re.compile(
        r"^(?:country\s*of\s*origin|made\s*in|consumer\s*care|customer\s*care|toll\s*free|helpline|m\.?\s*r\.?\s*p|maximum\s*retail|net\s*(?:qty|quantity|wt|weight|vol)|best\s*before|use\s*(?:by|before)|date\s*of|(?:mfg|mfd|mkt|mfq|mit|mig|miq|mkc)\.?\s*by|packed\s*by|pkd\.?\s*by|manufactured\s*by|marketed\s*by|for\s*repacking|unit\s*sale\s*price|usp|fssai\s*lic(?:ense)?\s*no|month\s*(?:&|and)\s*year|batch|lot\s*no)",
        re.IGNORECASE,
    )

    candidates = []
    for match in mfg_re.finditer(text):
        raw_block = match.group(1)
        if not raw_block:
            continue
        kept_lines = []
        for ln in [x.strip() for x in raw_block.split("\n") if x.strip()]:
            norm_ln = re.sub(r"^[^a-zA-Z0-9]+", "", ln).strip()
            if stop_line_re.match(norm_ln) or re.match(r"^(?:ingredients|nutrition|allergen|comparative\s+chart|protein\s+content|serving)\b", norm_ln, re.IGNORECASE):
                break
            cleaned_ln = re.sub(r"\s*[|~]+\s*$", "", norm_ln).rstrip(",").strip()
            if cleaned_ln:
                kept_lines.append(cleaned_ln)

        raw_val = _clean_manufacturer_lead(re.sub(r"^[:\-,\s]+", "", re.sub(r"\s+", " ", ", ".join(kept_lines))).strip())
        if len(raw_val) > 4 and not raw_val.isdigit() and re.search(r"[a-zA-Z]{3,}", raw_val) and "@" not in raw_val:
            has_pin = 1 if re.search(r"\b\d{3}\s?\d{3}\b", raw_val) else 0
            has_org = 1 if re.search(r"\b(?:ltd|limited|pvt|private|inc|corp|agro|foods|chemicals|consumer|products|industries|india)\b", raw_val, re.IGNORECASE) else 0
            score = has_pin * 30 + has_org * 20 + min(len(raw_val), 120)
            candidates.append(
                {"value": raw_val, "originalValue": match.group(0).strip(), "confidence": 0.90 if MANUFACTURER_ADDRESS_RE.search(raw_val) else 0.70, "manualVerificationRequired": not bool(MANUFACTURER_ADDRESS_RE.search(raw_val)) or bool(re.search(r"[|\[\]@]|\b(?:lot\s+no|characters?\s+of|approx\.?\s+values|nutrition|serving)\b", raw_val, re.IGNORECASE)), "score": score}
            )

    if candidates:
        candidates.sort(key=lambda c: c["score"], reverse=True)
        best = candidates[0]
        return {"value": best["value"], "originalValue": best["originalValue"], "confidence": best["confidence"], "manualVerificationRequired": best["manualVerificationRequired"]}

    suffix_re = re.compile(
        r"\b([A-Z0-9&][A-Za-z0-9&.,'\-\s]{1,60}?\b(?:Pvt\.?\s*Ltd\.?|Private\s*Limited|Limited|Ltd\.?|LLP|Industries(?:\s+Ltd\.?)?))(?=\s|[,;:]|$)",
        re.IGNORECASE,
    )
    non_company_re = re.compile(
        r"\b(?:limited\s*(?:offer|edition|time|period|stock|warranty)|nutrition|ingredients|directions|storage|instructions|serving)\b",
        re.IGNORECASE,
    )

    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    address_hint_re = re.compile(
        r"\b(?:\d{6}|mumbai|maharashtra|delhi|indore|haldia|bengal|pradesh|chambers|road|point|marg|floor|sector|plot|nagar|pin)\b",
        re.IGNORECASE,
    )
    suffix_candidates = []
    for i, line in enumerate(lines):
        if stop_line_re.match(line) or non_company_re.search(line):
            continue
        cm = suffix_re.search(line)
        if cm and cm.group(1):
            comp_name = _clean_manufacturer_lead(cm.group(1).strip())
            if len(comp_name) >= 4 and re.search(r"[a-zA-Z]{3,}", comp_name):
                full_val = _clean_manufacturer_lead(re.sub(r"^[:\-,\s]+", "", line).strip())
                match_index = full_val.lower().find(comp_name.lower())
                suffix = full_val[match_index + len(comp_name):].lstrip(" ,;:") if match_index >= 0 else ""
                full_val = comp_name + (", " + suffix if suffix and MANUFACTURER_ADDRESS_RE.search(suffix) and not non_company_re.search(suffix) else "")
                norm_full = re.sub(r"[,.;\s]+$", "", full_val)
                norm_comp = re.sub(r"[,.;\s]+$", "", comp_name)
                parts = [full_val.rstrip(",")]
                if norm_full == norm_comp or address_hint_re.search(full_val) or "," in full_val:
                    for j in range(i + 1, min(i + 4, len(lines))):
                        nxt = lines[j]
                        if stop_line_re.match(nxt) or non_company_re.search(nxt) or re.search(r"mrp|net\s*qty|for\s+ident|www\.|@", nxt, re.IGNORECASE):
                            continue
                        if "[" in nxt or len(re.findall(r"[a-zA-Z]{3,}", nxt)) < 1 or (j == i + 1 and not address_hint_re.search(nxt) and re.search(r"^\W*\w{1,4}\s+\d+$", nxt)):
                            continue
                        if address_hint_re.search(nxt) or MANUFACTURER_ADDRESS_RE.search(nxt):
                            parts.append(nxt)
                            if len(parts) >= 3:
                                break
                        else:
                            break
                joined_val = ", ".join(p.strip() for p in parts if p.strip())
                has_pin = 1 if re.search(r"\b\d{6}\b", joined_val) else 0
                has_addr = 1 if address_hint_re.search(joined_val) else 0
                sc = has_pin * 40 + has_addr * 20 + min(len(joined_val), 100)
                suffix_candidates.append({"value": joined_val, "originalValue": line, "confidence": 0.88 if MANUFACTURER_ADDRESS_RE.search(joined_val) else 0.70, "manualVerificationRequired": True, "score": sc})

    if suffix_candidates:
        suffix_candidates.sort(key=lambda c: c["score"], reverse=True)
        best_s = suffix_candidates[0]
        return {"value": best_s["value"], "originalValue": best_s["originalValue"], "confidence": best_s["confidence"], "manualVerificationRequired": True}

    return {"value": None, "originalValue": None, "confidence": 0.0}


def extract_dates(text: str) -> Dict[str, Dict[str, Any]]:
    """Extract Manufacturing/Packing Date and Best Before/Expiry Date."""
    if not text or not isinstance(text, str):
        return {
            "manufactureDate": {"value": None, "originalValue": None, "confidence": 0.0},
            "expiryDate": {"value": None, "originalValue": None, "confidence": 0.0},
        }

    date_pat = r"(\d{2}[\/.\-]\d{2}[\/.\-]\d{2,4}|\d{2}[\/.\-]\d{4}|\d{2}[\/.\-]\d{2}|[a-z]{3,9}\s*[\-,\/\s]?\s*\d{2,4})"
    mfg_re = re.compile(
        rf"(?:(?:date|month\s*(?:&|and)\s*year)\s*of\s*(?:import|manufacture|mfg|packing|packaging|pac\s*kaging|pkg)|(?:mfg|mfd|manufactured|packed|packing|packaging|pac\s*kaging|pkd|pkg|import(?:ed)?)\.?\s*(?:date|on)?)\s*[:\-~\s]*{date_pat}",
        re.IGNORECASE,
    )
    exp_re = re.compile(
        rf"(?:best\s*before|use\s*(?:by|before)|exp\.?\s*date|expiry\s*date|exp|expiry|bb)\s*[:\-~\s]*({date_pat[1:-1]}|\d+\s*(?:months?|days?|years?)\s*(?:from\s*(?:date\s*of\s*)?(?:packaging|packing|pkg|manufacture|mfg|mfd))?)",
        re.IGNORECASE,
    )

    def norm_date(raw: str) -> str:
        t = raw.strip()
        if re.match(r"^[a-z]{3,9}\s*[\-,\/]\s*\d{2,4}$", t, re.IGNORECASE):
            return re.sub(r"\s+", "", t.upper())
        return t

    mfg_m = mfg_re.search(text)
    exp_m = exp_re.search(text)
    mfg_res = (
        {"value": norm_date(mfg_m.group(1)), "originalValue": mfg_m.group(0).strip(), "confidence": 0.90}
        if mfg_m
        else {"value": None, "originalValue": None, "confidence": 0.0}
    )
    exp_res = (
        {"value": norm_date(exp_m.group(1)), "originalValue": exp_m.group(0).strip(), "confidence": 0.90, "dateEvidence": "explicit_label"}
        if exp_m
        else {"value": None, "originalValue": None, "confidence": 0.0}
    )

    if not mfg_res["value"] or not exp_res["value"]:
        has_mfg_anchor = bool(re.search(r"(?:(?:pkg|mfg|mfd|packed|pkd)\s*\.?\s*date|date\s*:)", text, re.IGNORECASE))
        has_exp_anchor = bool(re.search(r"(?:use\s*by|best\s*before|exp(?:iry)?\s*\.?\s*date|by\s*date)", text, re.IGNORECASE))
        if has_mfg_anchor and has_exp_anchor:
            # A bare "Date:" on its own row is allowed, but the expiry
            # label itself must not count as a second manufacturing anchor.
            has_distinct_mfg_anchor = bool(mfg_m or re.search(
                r"(?im)^\s*(?:(?:pkg|mfg|mfd|packed|pkd)\s*\.?\s*date|date)\s*[:\-~]?\s*$",
                text,
            ))
            delimited_dates = []
            compact_dates = []
            seen_keys = set()
            for raw_ln in text.split("\n"):
                ln = raw_ln.strip()
                if not ln or re.search(r"fssai|lic|1800|@|www\.|rs\.?|₹|\bmrp\b", ln, re.IGNORECASE):
                    continue
                dm = re.search(r"\b(\d{2})[\/.\-](\d{2})[\/.\-](\d{2,4})\b", ln)
                uncertain_fmt = False
                if not dm and len(ln) <= 18:
                    dm = re.match(r"^\s*(\d{2})[\/.\-]?(\d{2})[\/.\-]?(\d{2})\s*\.?\s*$", ln)
                    uncertain_fmt = bool(dm)
                if not dm:
                    continue
                dd, mm, yy_raw = int(dm.group(1)), int(dm.group(2)), dm.group(3)
                yy_full = int(yy_raw) if len(yy_raw) == 4 else (2000 + int(yy_raw))
                if not (1 <= dd <= 31 and 1 <= mm <= 12 and 2020 <= yy_full <= 2039):
                    continue
                key = (yy_full, mm, dd)
                if key not in seen_keys:
                    seen_keys.add(key)
                    fmt = f"{dd:02d}/{mm:02d}/{yy_raw}" if uncertain_fmt else dm.group(0).strip()
                    item = (key, fmt, ln, uncertain_fmt)
                    if uncertain_fmt:
                        compact_dates.append(item)
                    else:
                        delimited_dates.append(item)

            col_dates = delimited_dates if len(delimited_dates) >= 2 else (delimited_dates + compact_dates)
            if len(col_dates) >= 2:
                col_dates.sort(key=lambda item: item[0])
                earliest = col_dates[0]
                latest = col_dates[-1]
                if not mfg_res["value"] and earliest[0] < latest[0]:
                    mfg_res = {
                        "value": earliest[1],
                        "originalValue": earliest[2],
                        "confidence": 0.72 if earliest[3] else 0.80,
                        "uncertainCorrection": earliest[3],
                    }
                if not exp_res["value"] and earliest[0] < latest[0]:
                    exp_res = {
                        "value": latest[1],
                        "originalValue": latest[2],
                        "confidence": 0.72 if latest[3] else 0.80,
                        "uncertainCorrection": latest[3],
                        "dateEvidence": "unique_delimited_pair" if has_distinct_mfg_anchor and len(delimited_dates) == 2 and not earliest[3] and not latest[3] and len(col_dates) == 2 else None,
                    }

    return {"manufactureDate": mfg_res, "expiryDate": exp_res}


def extract_consumer_care(text: str) -> Dict[str, Any]:
    """Extract Consumer Care phone, toll-free, email, or care details block."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0}

    care_re = re.compile(
        r"(?:consumer|customer|helpline|care|feedback|toll\s*free)\s*(?:no\.?|number|cell|desk|details|email|toll\s*free|:|-)*\s*([+\d][\d\s\-]{7,14}|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})",
        re.IGNORECASE,
    )
    direct_m = care_re.search(text)
    toll_m = re.search(
        r"(?:(?:t?o?ll|0ll)\s*free(?:\s*(?:no\.?|number))?\s*[:\-]?\s*)?(1[89]00[\s\-]?\d{3,4}[\s\-]?\d{3,4})",
        text,
        re.IGNORECASE,
    )
    labeled_phone_m = re.search(
        r"(?:helpline|customer\s*care|consumer\s*care|call\s*(?:us)?|toll\s*free)\s*(?:no\.?|number|cell|:|-)*\s*([+\d][\d\s\-]{7,14})",
        text,
        re.IGNORECASE,
    )
    email_m = re.search(r"(?:e-?mail\s*[:\-]?\s*)?([a-z0-9._%+-]{2,}@[a-z0-9.-]{2,}\.\s*[a-z]{2,})", text, re.IGNORECASE)
    partial_email_m = re.search(
        r"(?:(?:consumer|customer|helpline|care|feedback|e-?mail)\s*[:\-]?\s*)([a-z0-9._%+-]*@[a-z0-9.-]{2,}(?:\.[a-z]*)?)",
        text,
        re.IGNORECASE,
    )

    phone_raw = None
    if direct_m and re.match(r"^[+\d]", direct_m.group(1).strip()):
        phone_raw = direct_m.group(1).strip()
    elif toll_m:
        phone_raw = toll_m.group(1).strip()
    elif labeled_phone_m:
        phone_raw = labeled_phone_m.group(1).strip()

    email_raw = None
    email_is_partial = False
    if email_m:
        email_raw = re.sub(r"\s+", "", email_m.group(1)).strip()
    elif direct_m and "@" in direct_m.group(1):
        cand_at = direct_m.group(1).strip()
        if re.match(r"^[a-z0-9._%+-]{2,}@[a-z0-9.-]{2,}\.[a-z]{2,}$", cand_at, re.IGNORECASE):
            email_raw = cand_at
        else:
            email_raw = cand_at
            email_is_partial = True
    elif partial_email_m:
        email_raw = re.sub(r"\s+", "", partial_email_m.group(1)).strip()
        email_is_partial = True

    if phone_raw and email_raw:
        combined = f"{phone_raw} | {email_raw}"
        return {
            "value": combined,
            "originalValue": combined,
            "confidence": 0.70 if email_is_partial else 0.90,
            "manualVerificationRequired": email_is_partial,
        }
    if direct_m and direct_m.group(1) and not email_is_partial:
        return {"value": direct_m.group(1).strip(), "originalValue": direct_m.group(0).strip(), "confidence": 0.88}
    if phone_raw:
        orig = toll_m.group(0).strip() if toll_m else (labeled_phone_m.group(0).strip() if labeled_phone_m else phone_raw)
        return {"value": phone_raw, "originalValue": orig, "confidence": 0.88}
    if email_raw:
        orig = (
            email_m.group(0).strip()
            if email_m
            else (partial_email_m.group(0).strip() if partial_email_m else email_raw)
        )
        return {
            "value": email_raw,
            "originalValue": orig,
            "confidence": 0.55 if email_is_partial else 0.85,
            "manualVerificationRequired": email_is_partial,
        }

    care_block = re.search(
        r"(?:consumer|customer)\s*care\s*(?:details|cell|desk|executive)?\s*[:\-]?\s*([^\n]+(?:\n[^\n]+){0,2})",
        text,
        re.IGNORECASE,
    )
    if care_block and care_block.group(1):
        cleaned = re.sub(r"\d*\s*\(?\s*servings?\s*per\s*pack[^,\n]*", "", care_block.group(1), flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", re.sub(r"\n+", ", ", cleaned)).strip()
        if len(cleaned) > 8 and re.search(r"[a-zA-Z]{3,}", cleaned):
            return {"value": cleaned, "originalValue": care_block.group(0).strip(), "confidence": 0.70}

    return {"value": None, "originalValue": None, "confidence": 0.0}


def extract_batch_number(text: str) -> Dict[str, Any]:
    """Extract Batch / Lot number declarations (e.g. Batch No: GP-402, Lot No: SS-991, B.No. ABC12)."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0}

    m = re.search(
        r"(?:batch\s*(?:no\.?|number|id)?|lot\s*(?:no\.?|number)|b\.?\s*no\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-\/]{1,24})",
        text,
        re.IGNORECASE,
    )
    if m and m.group(1):
        code = m.group(1).strip()
        if any(ch.isdigit() for ch in code) or len(code) >= 3:
            full_decl = re.sub(r"\s+", " ", m.group(0)).strip()
            return {
                "value": full_decl,
                "originalValue": full_decl,
                "confidence": 0.88,
            }
    return {"value": None, "originalValue": None, "confidence": 0.0}


def extract_country_of_origin(text: str) -> Dict[str, Any]:
    """Extract Country of Origin (single-line bounded)."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0}
    m = re.search(r"(?:country\s*of\s*origin|made\s*in|product\s*of)\s*[:\-]?\s*([a-zA-Z ]+)", text, re.IGNORECASE)
    if m and m.group(1):
        country = m.group(1).strip()
        if len(country) > 2:
            return {"value": country, "originalValue": m.group(0).strip(), "confidence": 0.92}
    return {"value": None, "originalValue": None, "confidence": 0.0}


def extract_unit_sale_price(text: str) -> Dict[str, Any]:
    """Extract Unit Sale Price (USP)."""
    if not text or not isinstance(text, str):
        return {"value": None, "originalValue": None, "confidence": 0.0}
    usp_prefix = re.search(
        r"(?:unit\s*sale\s*price|u\.?s\.?p\.?)\s*[:\-]?\s*((?:rs\.?|₹|inr)\s*[\d,]+(?:\.\d{1,2})?\s*(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l|ltr|unit|pc)[a-z]*)",
        text,
        re.IGNORECASE,
    )
    inline_usp = re.search(
        r"\(?\s*((?:rs\.?|₹|inr)\s*[\d,]+(?:\.\d{1,2})?\s*(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|ml|l|unit|pc))\s*\)?",
        text,
        re.IGNORECASE,
    )
    m = usp_prefix or inline_usp
    if m and m.group(1):
        return {"value": m.group(1).strip(), "originalValue": m.group(0).strip(), "confidence": 0.88}
    return {"value": None, "originalValue": None, "confidence": 0.0}


def extract_product_name_and_brand(text: str, image_type: str = "Front Label") -> Dict[str, Dict[str, Any]]:
    """Extract Product Name and Brand with noise filtering and manual-review propagation."""
    if not text or not isinstance(text, str):
        return {
            "productName": {"value": None, "originalValue": None, "confidence": 0.0},
            "brand": {"value": None, "originalValue": None, "confidence": 0.0},
        }

    def is_noise_line(line: str) -> bool:
        if not line or len(line) < 3 or is_non_product_identity_line(line):
            return True
        if re.match(r"^\d{1,2}[:.]\d{2}\b", line):
            return True
        if re.search(r"\b(?:lte|volte|4g|5g|wifi|kb/s|mb/s)\b", line, re.IGNORECASE):
            return True
        if re.match(r"^\d{1,3}\s*%$", line):
            return True
        if re.search(r"[\\|<>[\]{}=~]", line):
            return True

        raw_tokens = [t for t in line.split() if t]
        valid_words = []
        noise_tokens = 0
        for tok in raw_tokens:
            stripped = re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", tok)
            if not stripped:
                noise_tokens += 1
                continue
            is_valid = (
                bool(re.match(r"^[a-zA-Z]{3,}$", stripped))
                and bool(re.search(r"[aeiouy]", stripped, re.IGNORECASE))
                and not re.search(r"[bcdfghjklmnpqrstvwxz]{5,}", stripped, re.IGNORECASE)
            ) or bool(re.match(r"^(?:mp|1l|\d+(?:\.\d+)?(?:g|kg|ml|l))$", stripped, re.IGNORECASE))
            if is_valid:
                valid_words.append(stripped)
            else:
                noise_tokens += 1

        if not valid_words:
            return True
        if noise_tokens >= len(valid_words) and len(valid_words) <= 2:
            return True
        if re.match(r"^\d+\s+\d*\(", line) or re.search(r"\bservings?\b", line, re.IGNORECASE):
            return True

        short_letters = [t for t in raw_tokens if len(re.sub(r"[^a-zA-Z]", "", t)) <= 2]
        if len(short_letters) >= 2 and not COMMODITY_KEYWORD_RE.search(line):
            return True
        if len(raw_tokens) > 2 and (len(short_letters) / len(raw_tokens)) > 0.30 and not COMMODITY_KEYWORD_RE.search(line):
            return True

        if len(valid_words) == 1 and len(raw_tokens) == 1 and re.match(
            r"^(?:and|the|for|with|from|made|only|this|that|less|more|high|scan|visit)$", valid_words[0], re.IGNORECASE
        ):
            return True

        if re.search(
            r"\b(?:blinkit|zepto|instamart|swiggy|bigbasket|jiomart|amazon|flipkart|deliver(?:y|ing)?\s+in|add\s+to\s+cart|view\s+cart|checkout|product\s+details|key\s+features|highlights|ratings?\s*(?:&|and)?\s*reviews?|you\s+save|buy\s+now|out\s+of\s+stock|in\s+stock|free\s+delivery|see\s+all|view\s+all|\d+%\s*off)\b",
            line,
            re.IGNORECASE,
        ):
            return True

        if re.match(
            r"^(?:net\s*(?:qty|quantity|wt|weight|vol|volume|content)|m\.?\s*r\.?\s*p|maximum\s*retail|incl\.?\s*of|inclusive\s*of|mfg|mfd|mkt|mfq|mit|mig|date\s*of|packed|packing|packaging|pkd|best\s*before|use\s*by|exp|expiry|manufactured|marketed|imported|distributed|fssai|lic\.?\s*no|batch|lot\s*no|country\s*of\s*origin|made\s*in|consumer\s*care|customer\s*care|toll\s*free|helpline|email|ingredients|nutrition|nutritional|serving|servings|energy|protein|carbohydrate|allergen|storage|directions|caution|warning|unit\s*sale\s*price|usp|barcode|rs\.?|₹|inr|did\s*you\s*know|also\s*explore|for\s*repacking|please\s*scan|see\s*the\s*first|letters\s*of|for\s*guidelines|please\s*visit|store\s*in|keep\s*away|approximate\s*values|per\s*serve)\b",
            line,
            re.IGNORECASE,
        ):
            return True

        if re.match(r"^(?:[₹$€£]|rs\.?|inr)?\s*[\d,.\-\/]+\s*(?:kg|g|gm|gms|ml|l|ltr|pcs)?$", line, re.IGNORECASE):
            return True
        return False

    def clean_title(value: str) -> str:
        value = re.sub(r"\b(soya|soy)\s*[iIl]?([cg])hunks\b", r"\1 Chunks", value, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", re.sub(r"[’‘®™©]+$", "", value.replace("lodised", "Iodised"))).strip()

    is_front = "front" in image_type.lower()
    identity_commodity = re.compile(r"\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|juice|shampoo|toothpaste|detergent|iodised|evaporated|refined|soya|soy|chunks|granules|jeera|cumin|turmeric|haldi|coriander|spices?|chilli|chilly|besan|ghee|paneer|curd|cheese|noodles|ketchup|sauce|pickle|honey|oats|muesli|cornflakes|vermicelli|sanitizer|cleaner|lotion|wash|paste|snacks?|pasta|chocolate|cookies?|wipes|batteries|pens?|pencils?|notebook|tissues|kettle|toaster|mixer|charger|cable|bulb|headphones|earphones|speaker|iron|fan|bottle|container|pressure cooker|towel|shoes|shirt|socks)\b", re.IGNORECASE)
    def empty():
        return {"value": None, "originalValue": None, "confidence": 0.0}
    def make_brand(value, confidence, uncertain=False):
        return {"value": value, "originalValue": value, "confidence": confidence,
                "manualVerificationRequired": uncertain or confidence < .75} if value and assess_declaration_value_quality("brand", value, confidence)["isValid"] else empty()

    raw_lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    ad_idx = next((i for i, line in enumerate(raw_lines) if re.search(r"\b(?:also\s+available|other\s+variants|try\s+our)\b", line, re.IGNORECASE)), len(raw_lines))
    raw_lines = raw_lines[:ad_idx]
    candidates = []
    explicit_brand = None
    observed_brand = None
    for idx, raw in enumerate(raw_lines):
        explicit = re.match(r"^(?:product\s*name|name\s*of\s*(?:the\s*)?(?:product|commodity)|generic\s*name|commodity\s*name)\s*[:=-]\s*(.+)$", raw, re.IGNORECASE)
        if explicit and assess_declaration_value_quality("productName", clean_title(explicit[1]), .90)["isValid"]:
            candidates.append({"name":clean_title(explicit[1]),"original":explicit[1],"score":150,"confidence":.90,"explicit":True})
        labelled_brand = re.match(r"^brand(?:\s*name)?\s*[:=-]\s*(.+)$", raw, re.IGNORECASE)
        if labelled_brand and not is_non_product_identity_line(labelled_brand[1]):
            explicit_brand = make_brand(clean_title(labelled_brand[1]), .88)
        clean = clean_title(raw)
        known = RECOGNIZED_BRAND_RE.fullmatch(clean)
        if not known or is_non_product_identity_line(clean):
            continue
        observed_brand = observed_brand or make_brand(known[0], .88 if is_front else .70, not is_front)
        nxt = clean_title(raw_lines[idx+1]) if idx+1 < len(raw_lines) else ""
        if nxt and not is_noise_line(nxt) and identity_commodity.search(nxt) and len(nxt.split())<=6:
            candidates.append({"name":f"{clean} {nxt}","original":f"{raw}\n{raw_lines[idx+1]}","score":125,"confidence":.88,
                               "repaired":re.sub(r"\s+","",nxt.lower()) != re.sub(r"\s+","",raw_lines[idx+1].lower())})

    # A front-label title can end in a pack size, e.g. JEERA - 200g.
    # Recover only a clean, observed commodity name before an explicit separator;
    # keep the full OCR line for coordinates and force manual review.
    if is_front:
        for raw in raw_lines:
            sized_title = re.fullmatch(r"([A-Za-z]{2,}(?:\s+[A-Za-z]{2,}){0,5})\s+[-–—]\s*(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)\s*(?:kg|g|gm|grams?|ml|l|litres?|liters?)", raw, re.IGNORECASE)
            if not sized_title or is_non_product_identity_line(raw):
                continue
            name = clean_title(sized_title[1])
            if identity_commodity.search(name) and not is_noise_line(name) and not re.search(r"\b(?:get|free|extra|save|offer|net|weight|quantity|per|serving|contains?)\b", name, re.IGNORECASE):
                candidates.append({"name":name,"original":raw,"score":110,"confidence":.78,"repaired":True})

    for raw_ln in raw_lines:
        im = re.search(
            r"\b([A-Z][a-zA-Z0-9&'.-]{1,18}(?:\s+[A-Z][a-zA-Z0-9&'.-]{1,18}){1,3})\s+(?:is\s+made\s+with|provides|contains|'s\s+recyclable)\b",
            raw_ln,
        )
        if im and im.group(1) and not is_noise_line(im.group(1)) and (RECOGNIZED_BRAND_RE.search(im.group(1)) or identity_commodity.search(im.group(1))) and not is_non_product_identity_line(raw_ln):
            candidates.append({"name": clean_title(im.group(1)), "score": 88, "confidence": 0.85})

    clean_lines = [ln for ln in raw_lines if not re.match(r"^(?:brand(?:\s*name)?|product\s*name|name\s*of\s*(?:the\s*)?(?:product|commodity)|generic\s*name|commodity\s*name)\s*[:=-]", ln, re.IGNORECASE) and not is_noise_line(clean_title(ln))]
    for idx, line in enumerate(clean_lines):
        cleaned = re.sub(r"[\s:;,\-•·]+$", "", clean_title(line)).strip()
        words = [w for w in cleaned.split() if w]
        if not words:
            continue
        has_comm = 1 if identity_commodity.search(cleaned) else 0
        if re.search(r"[:;]|\b(?:and|or|brand|with|of)\s*$", cleaned, re.IGNORECASE):
            continue
        if re.search(r"\b(?:is|are|was|with|that|owing|please|visit|scan)\b", cleaned, re.IGNORECASE) and len(words) > 5:
            continue

        if len(words)>7 or (len(words)==1 and not has_comm):
            continue
        if len(words)>2 and re.search(r"\b(?:in|of|for|and)\b",cleaned,re.IGNORECASE) and re.search(r"[,;]",cleaned):
            continue
        stray = sum(
            1
            for w in words
            if not re.match(r"^[a-zA-Z]{2,}[®™©.,-]*$", w)
            and not re.match(r"^\d+(?:\.\d+)?(?:g|kg|ml|l)$", w, re.IGNORECASE)
        )
        clipped_count = sum(1 for w in words if has_suspicious_clipped_onset(w))
        score = 50 - min(idx * 4, 24) - stray * 12 - clipped_count * 30
        if 2 <= len(words) <= 6:
            score += 20
        elif len(words) == 1:
            score -= 12
        if has_comm:
            score += 22
        if RECOGNIZED_BRAND_RE.search(cleaned):
            score += 28

        conf = 0.55 if (clipped_count > 0 or stray >= 2 or (len(words) == 1 and not has_comm)) else 0.80
        candidates.append({"name": cleaned, "score": score, "confidence": conf, "original": line, "repaired":re.sub(r"\s+","",cleaned.lower())!=re.sub(r"\s+","",line.lower())})

    for best in sorted(candidates,key=lambda candidate: candidate["score"],reverse=True):
        has_comm = bool(identity_commodity.search(best["name"]))
        brand_match = RECOGNIZED_BRAND_RE.search(best["name"])
        words = best["name"].split()
        is_title_case = 2 <= len(words) <= 6 and all(re.match(r"^[A-Z][a-zA-Z0-9&'.-]{2,}$", w) or re.fullmatch(r"\d+(?:\.\d+)?(?:g|kg|ml|l)", w, re.IGNORECASE) for w in words)
        if not (best.get("explicit") or has_comm or (is_front and is_title_case and best["score"]>=70)):
            continue
        conf = best["confidence"]
        if best.get("repaired") or (not best.get("explicit") and not brand_match and not (is_front and has_comm and is_title_case)):
            conf = min(conf,.69)
        name_check = assess_declaration_value_quality("productName", best["name"], conf)
        if not name_check["isValid"]:
            continue
        brand = explicit_brand if explicit_brand and explicit_brand.get("value") else (make_brand(brand_match[0], .85 if is_front else .70, not is_front) if brand_match else observed_brand or empty())
        return {"productName":{"value":best["name"],"originalValue":best.get("original") or best["name"],"confidence":conf,
                 "manualVerificationRequired":bool(best.get("repaired") or (not best.get("explicit") and not is_front) or name_check["needsReview"] or conf<.75)},
                "brand":brand}
    return {"productName":empty(),"brand":explicit_brand if explicit_brand and explicit_brand.get("value") else observed_brand or empty()}
