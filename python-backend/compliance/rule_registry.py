"""
Authoritative Legal Metrology (Packaged Commodities) Rules, 2011 repository
mirroring JS ruleRepository.js (PC_RULES_2011_V1) for Phase 10F.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

RULE_SET_VERSION = "PC_RULES_2011_V1"

PRODUCT_CATEGORIES: Dict[str, Dict[str, str]] = {
    "GENERAL_PACKAGED": {"id": "GENERAL_PACKAGED", "name": "General Pre-Packaged Goods"},
    "GENERAL_PREPACKED": {"id": "GENERAL_PREPACKED", "name": "General Pre-Packaged Goods"},
    "FOOD_GROCERY": {"id": "FOOD_GROCERY", "name": "Food & Grocery"},
    "BEVERAGES": {"id": "BEVERAGES", "name": "Beverages"},
    "COSMETICS": {"id": "COSMETICS", "name": "Cosmetics & Beauty"},
    "PERSONAL_CARE": {"id": "PERSONAL_CARE", "name": "Personal Care"},
    "HOUSEHOLD": {"id": "HOUSEHOLD", "name": "Household Goods"},
    "ELECTRONICS": {"id": "ELECTRONICS", "name": "Electronics & Appliances"},
    "IMPORTED": {"id": "IMPORTED", "name": "Imported Packaged Goods"},
    "OTHER": {"id": "OTHER", "name": "Other Commodities"},
}

RULES_REPOSITORY: List[Dict[str, Any]] = [
    {
        "id": "REQ_01",
        "name": "Name & Address of Manufacturer / Packer / Importer",
        "description": "The name and complete address of the manufacturer, packer, or importer must appear on every packaged commodity label.",
        "category": "Name & Address",
        "requirementType": "MANDATORY",
        "applicability": "UNIVERSAL",
        "validationType": "TEXT_PATTERN",
        "ruleReference": "Rule 6(1)(a) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "manufacturer",
        "applicableCategories": ["ALL"],
        "patterns": [r"(?:mfd|mfg|mkt|manufactured|packed|packer|importer|marketed).*by"],
    },
    {
        "id": "REQ_02",
        "name": "Common or Generic Name of Commodity",
        "description": "Every package shall bear the clear common or generic name of the commodity contained in it, avoiding deceptive trade names.",
        "category": "Common/Generic Name",
        "requirementType": "MANDATORY",
        "applicability": "UNIVERSAL",
        "validationType": "PRESENCE",
        "ruleReference": "Rule 6(1)(b) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "productName",
        "applicableCategories": ["ALL"],
        "patterns": [r"^.+$"],
    },
    {
        "id": "REQ_03",
        "name": "Net Quantity Declaration in Standard SI Units",
        "description": "Net quantity must be declared in standard SI units (g, kg, ml, L, or pcs) without non-standard symbols.",
        "category": "Net Quantity",
        "requirementType": "MANDATORY",
        "applicability": "UNIVERSAL",
        "validationType": "QUANTITY",
        "ruleReference": "Rule 6(1)(c) & Rule 11 — Legal Metrology (PC) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "netQuantity",
        "applicableCategories": ["ALL"],
        "patterns": [r"\d+\s*(?:g|kg|ml|l|ltr|litre|liter|mg|pcs|pieces|nos|units|gm)"],
    },
    {
        "id": "REQ_04",
        "name": "Maximum Retail Price (MRP) Declaration",
        "description": "MRP inclusive of all taxes must be declared clearly with currency symbol (₹ or Rs.) and tax inclusion clause.",
        "category": "MRP",
        "requirementType": "MANDATORY",
        "applicability": "UNIVERSAL",
        "validationType": "CURRENCY",
        "ruleReference": "Rule 6(1)(e) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "mrp",
        "applicableCategories": ["ALL"],
        "patterns": [r"mrp|maximum retail price|₹|rs\.?\s*\d+"],
    },
    {
        "id": "REQ_05",
        "name": "Date of Manufacture / Packing / Import / Expiry",
        "description": "The month and year of manufacture/packing/import is required. Perishable goods require Expiry/Best Before date.",
        "category": "Month & Year",
        "requirementType": "CONDITIONAL",
        "applicability": "CONDITION_BASED",
        "validationType": "DATE",
        "ruleReference": "Rule 6(1)(d) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "manufactureDate",
        "applicableCategories": ["ALL"],
        "patterns": [
            r"(?:mfg|mfd|manufactured|packed|packing|imported|import)\s*(?:date|on|:)?\s*\d{2}[\/\-]\d{4}",
            r"(?:best before|use by|expiry|exp|bb)\s*:?\s*\d{2}[\/\-]\d{4}",
        ],
    },
    {
        "id": "REQ_06",
        "name": "Consumer Care Contact Information",
        "description": "Name, address, telephone helpline number, and email address of designated consumer complaint office must be declared.",
        "category": "Consumer Care Details",
        "requirementType": "MANDATORY",
        "applicability": "UNIVERSAL",
        "validationType": "TEXT_PATTERN",
        "ruleReference": "Rule 6(1)(f) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "MEDIUM",
        "dataKey": "consumerCare",
        "applicableCategories": ["ALL"],
        "patterns": [
            r"(?:consumer|helpline|care|toll.?free|contact)\s*(?:no|number|:)?\s*[+\d\s\-]+",
            r"1[89]00\s*[-\s]?\d{3,4}\s*[-\s]?\d{3,4}",
        ],
    },
    {
        "id": "REQ_07",
        "name": "Country of Origin Declaration",
        "description": "For pre-packaged commodities imported from abroad, country of origin is mandatory under Rule 6(2). For domestic products, it is optional/informational.",
        "category": "Country of Origin",
        "requirementType": "CONDITIONAL",
        "applicability": "CATEGORY_SPECIFIC",
        "validationType": "TEXT_PATTERN",
        "ruleReference": "Rule 6(2) — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "HIGH",
        "dataKey": "countryOfOrigin",
        "applicableCategories": ["IMPORTED", "OTHER"],
        "patterns": [r"(?:country of origin|made in|product of)\s*:?\s*[a-z\s]+"],
    },
    {
        "id": "REQ_08",
        "name": "Unit Sale Price (USP) Declaration",
        "description": "Declaration of price per unit (per g/kg/ml/L/pc) is mandatory for packages containing > 1 kg/L or multi-packs under 2021 Amendment.",
        "category": "Unit Sale Price",
        "requirementType": "CONDITIONAL",
        "applicability": "CONDITION_BASED",
        "validationType": "CURRENCY",
        "ruleReference": "Rule 6(1)(g) — Legal Metrology (PC) Rules, 2011 (Amendment 2021)",
        "severity": "MEDIUM",
        "dataKey": "unitSalePrice",
        "applicableCategories": ["ALL"],
        "patterns": [r"(?:unit sale price|usp|rs\.?\s*\d+.*per\s*(?:g|kg|ml|l|piece))"],
    },
    {
        "id": "REQ_09",
        "name": "Batch / Lot Number Declaration",
        "description": "Batch or Lot identification code for quality traceability. Mandatory for Food, Beverages & Cosmetics; Informational for General Goods.",
        "category": "Category Specific & Inspection",
        "requirementType": "CONDITIONAL",
        "applicability": "CATEGORY_SPECIFIC",
        "validationType": "TEXT_PATTERN",
        "ruleReference": "Rule 6(1) & FSSAI / Cosmetics Regulations",
        "severity": "MEDIUM",
        "dataKey": "batchNumber",
        "applicableCategories": ["FOOD_GROCERY", "BEVERAGES", "COSMETICS", "PERSONAL_CARE"],
        "patterns": [r"(?:batch|lot|b\.?no|code)\s*:?\s*[a-z0-9\-\.\s]+"],
    },
    {
        "id": "REQ_10",
        "name": "Declaration Font Height & Legibility Inspection",
        "description": "Height of letters and numerals must meet Rule 9 dimensions (1.5mm to 6mm depending on principal display area). Requires officer measurement.",
        "category": "Category Specific & Inspection",
        "requirementType": "INFORMATIONAL",
        "applicability": "UNIVERSAL",
        "validationType": "MANUAL_REVIEW",
        "ruleReference": "Rule 9 — Legal Metrology (Packaged Commodities) Rules, 2011",
        "severity": "LOW",
        "dataKey": "fontHeightCheck",
        "applicableCategories": ["ALL"],
        "patterns": [],
    },
]


def get_rule_set(version: str = RULE_SET_VERSION) -> List[Dict[str, Any]]:
    return RULES_REPOSITORY


def get_rule_by_id(rule_id: str) -> Optional[Dict[str, Any]]:
    for rule in RULES_REPOSITORY:
        if rule["id"] == rule_id:
            return rule
    return None
