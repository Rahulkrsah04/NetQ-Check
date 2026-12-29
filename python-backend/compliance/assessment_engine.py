"""
Legal Metrology Compliance Assessment Engine (Phase 10F).
Mirrors JS complianceEngine.js with full support for normalized Python/JS declaration inputs.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from normalization import normalize_declaration_field, normalize_extracted_data

from .applicability import determine_rule_applicability
from .result_schema import (
    build_requirement_assessment,
    calculate_summary_stats,
    classify_issues,
    determine_overall_compliance_status,
)
from .rule_registry import PRODUCT_CATEGORIES, RULE_SET_VERSION, get_rule_set
from .validators import (
    validate_address,
    validate_date,
    validate_manual_review,
    validate_mrp,
    validate_phone,
    validate_presence,
    validate_quantity,
    validate_text,
    validate_usp,
)


def _normalize_input_if_needed(raw_input: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    data = raw_input or {}
    normalized: Dict[str, Any] = {}
    base = normalize_extracted_data({})

    for k, default_entry in base.items():
        if k not in data:
            normalized[k] = default_entry
            continue
        entry = data.get(k)
        if not isinstance(entry, dict):
            normalized[k] = normalize_declaration_field(k, {"value": entry, "confidence": 0.9 if entry else 0.0})
            continue

        is_manual = bool(entry.get("manualOverride") or entry.get("isManualEdit"))
        details = entry.get("parsedDetails") if isinstance(entry.get("parsedDetails"), dict) else None
        raw_str = "" if entry.get("value") is None else str(entry.get("value")).strip()
        details_raw = "" if not details or details.get("rawValue") is None else str(details.get("rawValue")).strip()

        if not is_manual and details is not None and raw_str == details_raw:
            normalized[k] = dict(entry)
        else:
            fresh = normalize_declaration_field(k, entry)
            # Preserve manual/evidence extras on the entry
            merged = dict(entry)
            merged.update(fresh)
            normalized[k] = merged

    for k, entry in data.items():
        if k not in normalized and k != "rawOCRText":
            normalized[k] = normalize_declaration_field(k, entry) if isinstance(entry, dict) else entry
    return normalized


def _evaluate_single_rule(
    rule: Dict[str, Any],
    category: Dict[str, str],
    normalized_data: Dict[str, Any],
    rule_set_version: str,
    image_quality_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    applicability = determine_rule_applicability(rule, category, normalized_data)
    field_item = normalized_data.get(rule["dataKey"])
    if not isinstance(field_item, dict):
        field_item = {"value": field_item, "confidence": 0.9 if field_item else 0.0} if field_item else {}

    raw_value = field_item.get("value")
    normalized_value = field_item.get("normalizedValue") if field_item.get("normalizedValue") is not None else raw_value
    confidence = float(field_item.get("confidence") or 0.0)
    rejected_as_noise = bool(field_item.get("rejectedAsNoise"))
    manual_override = bool(field_item.get("manualOverride") or field_item.get("isManualEdit"))
    source_evidence = field_item.get("evidence") or {
        "imageId": field_item.get("sourceImageId"),
        "imageType": field_item.get("sourceImageType"),
        "boundingBox": field_item.get("boundingBox") or field_item.get("imageRegion"),
        "originalValue": field_item.get("originalValue"),
    }

    if not applicability["isApplicable"]:
        return build_requirement_assessment(
            rule=rule,
            rule_set_version=rule_set_version,
            status="NOT_APPLICABLE",
            observed_value=raw_value,
            normalized_value=normalized_value,
            expected_requirement=applicability["applicabilityReason"],
            explanation=applicability["applicabilityReason"],
            confidence=1.0,
            manual_verification_required=False,
            source_evidence=source_evidence,
            manual_override=manual_override,
            rejected_as_noise=rejected_as_noise,
        )

    parsed_details = field_item.get("parsedDetails")
    val_type = rule["validationType"]
    data_key = rule["dataKey"]

    if rejected_as_noise:
        val_res = {"isValid": False, "reason": f"Rejected noisy OCR candidate ({field_item.get('rejectionReason') or 'noise'})"}
    elif data_key == "unitSalePrice":
        val_res = validate_usp(raw_value, parsed_details)
    elif val_type == "CURRENCY" and data_key == "mrp":
        val_res = validate_mrp(raw_value, parsed_details)
    elif val_type == "QUANTITY":
        val_res = validate_quantity(raw_value, parsed_details)
    elif val_type == "DATE":
        val_res = validate_date(raw_value, parsed_details)
    elif val_type == "MANUAL_REVIEW":
        val_res = validate_manual_review(raw_value)
    elif data_key == "consumerCare":
        val_res = validate_phone(raw_value, parsed_details)
    elif data_key == "manufacturer":
        val_res = validate_address(raw_value, parsed_details)
    elif val_type == "TEXT_PATTERN":
        pattern_input = raw_value
        if data_key == "countryOfOrigin" and raw_value and str(raw_value).strip():
            orig_val = field_item.get("originalValue") or source_evidence.get("originalValue")
            if orig_val and str(orig_val).strip():
                orig_check = validate_text(str(orig_val), rule.get("patterns"))
                if orig_check.get("isValid") and not orig_check.get("isWarning"):
                    pattern_input = str(orig_val)
        val_res = validate_text(pattern_input, rule.get("patterns"))
    else:
        val_res = validate_presence(raw_value)

    is_undetected = raw_value is None or str(raw_value).strip() == ""
    has_insufficient_quality = bool((image_quality_context or {}).get("hasInsufficientQuality"))

    status = "PASS"
    explanation = val_res["reason"]
    manual_req = False
    unreadable_due_to_quality = False

    if not val_res["isValid"]:
        if applicability["isMandatory"] or rule["requirementType"] == "MANDATORY":
            if is_undetected and has_insufficient_quality:
                status = "REVIEW"
                manual_req = True
                unreadable_due_to_quality = True
                explanation = (
                    "Declaration not detected, but uploaded image quality is insufficient (blurry or poor quality). "
                    "Manual verification or a clearer photograph is required."
                )
            else:
                status = "FAIL"
                explanation = val_res["reason"]
        else:
            status = "NOT_DETECTED"
            explanation = f"Optional declaration not detected ({val_res['reason']})"
    else:
        if val_res.get("isManualReview") or val_type == "MANUAL_REVIEW":
            status = "REVIEW"
            manual_req = True
            explanation = val_res["reason"]
        elif field_item.get("manualVerificationRequired"):
            status = "REVIEW"
            manual_req = True
            explanation = f"Declaration detected ({round(confidence * 100)}% OCR confidence) but flagged for manual verification."
        elif not manual_override and confidence < 0.75:
            status = "REVIEW"
            manual_req = True
            explanation = f"Declaration detected but OCR confidence is low ({round(confidence * 100)}%). Manual verification required."
        elif val_res.get("isWarning"):
            status = "REVIEW"
            manual_req = True
            explanation = val_res["reason"]
        else:
            status = "PASS"
            explanation = val_res["reason"]

    return build_requirement_assessment(
        rule=rule,
        rule_set_version=rule_set_version,
        status=status,
        observed_value=raw_value,
        normalized_value=normalized_value,
        expected_requirement=applicability["applicabilityReason"],
        explanation=explanation,
        confidence=confidence,
        manual_verification_required=manual_req,
        source_evidence=source_evidence,
        manual_override=manual_override,
        rejected_as_noise=rejected_as_noise,
        unreadable_due_to_quality=unreadable_due_to_quality,
    )


def evaluate_compliance(
    declarations: Optional[Dict[str, Any]],
    product_category: Union[str, Dict[str, Any]] = "GENERAL_PACKAGED",
    *,
    rule_set_version: str = RULE_SET_VERSION,
    image_quality_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate all Legal Metrology rules (REQ_01..REQ_10) against declarations and category.
    """
    cat_id = product_category.get("id") if isinstance(product_category, dict) else product_category
    category = PRODUCT_CATEGORIES.get(cat_id or "", PRODUCT_CATEGORIES["GENERAL_PACKAGED"])

    normalized_data = _normalize_input_if_needed(declarations)
    rules = get_rule_set(rule_set_version)

    assessments: List[Dict[str, Any]] = [
        _evaluate_single_rule(
            rule,
            category,
            normalized_data,
            rule_set_version,
            image_quality_context=image_quality_context,
        )
        for rule in rules
    ]

    summary = calculate_summary_stats(assessments)
    overall_status = determine_overall_compliance_status(assessments)
    issues = classify_issues(assessments)
    review_items = [a for a in assessments if a["manualVerificationRequired"] or a["status"] == "REVIEW"]

    return {
        "success": True,
        "ruleSetVersion": rule_set_version,
        "engineVersion": "3.0.0-py",
        "category": category,
        "overallStatus": overall_status,
        "complianceScore": summary["complianceScore"],
        "passedCount": summary["pass"],
        "failedCount": summary["fail"],
        "reviewCount": summary["review"],
        "notApplicableCount": summary["notApplicable"],
        "summary": summary,
        "assessments": assessments,
        "checks": assessments,
        "issues": issues,
        "reviewItems": review_items,
        "normalizedData": normalized_data,
    }
