"""
Rule applicability engine mirroring JS applicabilityEngine.js (Phase 10F).
"""

from __future__ import annotations

from typing import Any, Dict, Union

from .rule_registry import PRODUCT_CATEGORIES


def determine_rule_applicability(
    rule: Dict[str, Any],
    product_category: Union[str, Dict[str, Any]],
    normalized_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Determine if a requirement rule applies to the category and package attributes."""
    cat_id = product_category.get("id") if isinstance(product_category, dict) else product_category
    category = PRODUCT_CATEGORIES.get(cat_id or "", PRODUCT_CATEGORIES["GENERAL_PACKAGED"])
    data = normalized_data or {}

    applicability = rule.get("applicability")
    rule_id = rule.get("id")

    if applicability == "UNIVERSAL":
        return {
            "isApplicable": True,
            "isMandatory": rule.get("requirementType") == "MANDATORY",
            "applicabilityReason": f"Statutory declaration required for all retail pre-packaged commodities under {rule['ruleReference']}",
        }

    if applicability == "CATEGORY_SPECIFIC":
        is_match = "ALL" in rule["applicableCategories"] or category["id"] in rule["applicableCategories"]

        if rule_id == "REQ_07":
            if category["id"] == "IMPORTED":
                return {
                    "isApplicable": True,
                    "isMandatory": True,
                    "applicabilityReason": "Mandatory: Country of origin must be stated explicitly on imported commodities under Rule 6(2)",
                }
            return {
                "isApplicable": False,
                "isMandatory": False,
                "applicabilityReason": f"Not Applicable: Country of origin is optional/informational for domestic {category['name']} (Rule 6(2))",
            }

        if rule_id == "REQ_09":
            if category["id"] in ("FOOD_GROCERY", "BEVERAGES", "COSMETICS", "PERSONAL_CARE"):
                return {
                    "isApplicable": True,
                    "isMandatory": True,
                    "applicabilityReason": f"Mandatory: Batch/Lot traceability number required for {category['name']}",
                }
            return {
                "isApplicable": False,
                "isMandatory": False,
                "applicabilityReason": f"Not Applicable: Batch number is optional trace code for {category['name']}",
            }

        return {
            "isApplicable": is_match,
            "isMandatory": is_match and rule.get("requirementType") == "MANDATORY",
            "applicabilityReason": (
                f"Applicable requirement for {category['name']}"
                if is_match
                else f"Not Applicable for {category['name']}"
            ),
        }

    if applicability == "CONDITION_BASED":
        if rule_id == "REQ_05":
            if category["id"] in ("FOOD_GROCERY", "BEVERAGES", "COSMETICS", "PERSONAL_CARE"):
                return {
                    "isApplicable": True,
                    "isMandatory": True,
                    "applicabilityReason": f"Mandatory: Expiry or Best Before date required for perishable {category['name']}",
                }
            if category["id"] == "IMPORTED":
                return {
                    "isApplicable": True,
                    "isMandatory": True,
                    "applicabilityReason": "Mandatory: Month and Year of Import required for imported pre-packaged commodities",
                }
            return {
                "isApplicable": True,
                "isMandatory": True,
                "applicabilityReason": "Mandatory: Month and Year of manufacture or packing required under Rule 6(1)(d)",
            }

        if rule_id == "REQ_08":
            qty_data = data.get("netQuantity") or {}
            canonical_unit = qty_data.get("canonicalUnit")
            canonical_val = float(qty_data.get("canonicalValue") or 0.0)
            parsed = qty_data.get("parsedDetails") or {}
            orig_unit = parsed.get("originalUnit") or parsed.get("unit") or ""
            orig_val = float(parsed.get("originalNumericValue") or parsed.get("numericValue") or 0.0)

            is_large = (
                (canonical_unit in ("g", "ml") and canonical_val > 1000.0)
                or (orig_unit == "kg" and orig_val > 1.0)
                or (orig_unit == "g" and orig_val > 1000.0)
                or (orig_unit == "L" and orig_val > 1.0)
                or (orig_unit == "ml" and orig_val > 1000.0)
            )
            if is_large:
                return {
                    "isApplicable": True,
                    "isMandatory": True,
                    "applicabilityReason": "Mandatory: Unit Sale Price (USP) required for net quantity exceeding 1 kg / 1 L under Rule 6(1)(g)",
                }
            return {
                "isApplicable": False,
                "isMandatory": False,
                "applicabilityReason": "Not Applicable: Unit Sale Price is optional for single packages <= 1 kg / 1 L where MRP equals unit rate",
            }

    return {
        "isApplicable": True,
        "isMandatory": rule.get("requirementType") == "MANDATORY",
        "applicabilityReason": "Standard statutory check",
    }
