"""
Compliance assessment result builder & summary/score helpers (Phase 10F).
Preserves both Phase 10F Python contract fields and JS complianceEngine compatibility keys.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .rule_registry import RULE_SET_VERSION


def build_requirement_assessment(
    *,
    rule: Dict[str, Any],
    rule_set_version: str,
    status: str,
    observed_value: Optional[str],
    normalized_value: Optional[str],
    expected_requirement: str,
    explanation: str,
    confidence: float,
    manual_verification_required: bool,
    source_evidence: Optional[Dict[str, Any]] = None,
    manual_override: bool = False,
    rejected_as_noise: bool = False,
    unreadable_due_to_quality: bool = False,
) -> Dict[str, Any]:
    conf = round(float(confidence or 0.0), 4)
    conf_level = "high" if conf >= 0.90 else ("moderate" if conf >= 0.75 else "review_recommended")
    return {
        "ruleId": rule["id"],
        "requirementId": rule["id"],
        "requirementName": rule["name"],
        "requirement": rule["name"],
        "ruleSetVersion": rule_set_version or RULE_SET_VERSION,
        "fieldName": rule["dataKey"],
        "dataKey": rule["dataKey"],
        "ruleType": rule["requirementType"],
        "applicability": rule["applicability"],
        "validationType": rule["validationType"],
        "category": rule["category"],
        "severity": rule["severity"],
        "ruleReference": rule["ruleReference"],
        "status": status,
        "observedValue": observed_value,
        "extractedValue": observed_value,
        "value": observed_value,
        "normalizedValue": normalized_value,
        "expectedRequirement": expected_requirement,
        "expectedCondition": expected_requirement,
        "explanation": explanation,
        "reason": explanation,
        "confidence": conf,
        "confidenceLevel": conf_level,
        "manualVerificationRequired": bool(manual_verification_required),
        "manualOverride": bool(manual_override),
        "rejectedAsNoise": bool(rejected_as_noise),
        "unreadableDueToQuality": bool(unreadable_due_to_quality),
        "sourceEvidence": source_evidence,
        "evidence": source_evidence,
    }


def calculate_summary_stats(assessments: List[Dict[str, Any]]) -> Dict[str, Any]:
    applicable = [a for a in assessments if a.get("status") != "NOT_APPLICABLE"]
    passed = sum(1 for a in assessments if a.get("status") == "PASS")
    failed = sum(1 for a in assessments if a.get("status") == "FAIL")
    review = sum(1 for a in assessments if a.get("status") == "REVIEW")
    not_applicable = sum(1 for a in assessments if a.get("status") == "NOT_APPLICABLE")
    not_detected = sum(1 for a in assessments if a.get("status") == "NOT_DETECTED")
    score = round((passed / len(applicable)) * 100.0, 2) if applicable else 100.0
    return {
        "total": len(assessments),
        "applicable": len(applicable),
        "pass": passed,
        "fail": failed,
        "review": review,
        "notApplicable": not_applicable,
        "notDetected": not_detected,
        "complianceScore": score,
    }


def determine_overall_compliance_status(assessments: List[Dict[str, Any]]) -> str:
    applicable = [a for a in assessments if a.get("status") != "NOT_APPLICABLE"]
    has_fail = any(a.get("status") == "FAIL" for a in applicable)
    if has_fail:
        return "NON_COMPLIANT"

    has_substantive_review = any(
        a.get("status") == "REVIEW"
        and a.get("severity") in ("HIGH", "MEDIUM")
        and (float(a.get("confidence") or 0.0) < 0.75 or bool(a.get("manualVerificationRequired")))
        for a in applicable
    )
    if has_substantive_review:
        return "NEEDS_REVIEW"
    return "COMPLIANT"


def classify_issues(assessments: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    critical = [a for a in assessments if a.get("status") == "FAIL" and a.get("severity") == "HIGH"]
    warning = [
        a
        for a in assessments
        if (a.get("status") == "FAIL" and a.get("severity") != "HIGH")
        or (a.get("status") == "REVIEW" and float(a.get("confidence") or 0.0) >= 0.75)
    ]
    review = [
        a
        for a in assessments
        if a.get("status") == "REVIEW"
        and (float(a.get("confidence") or 0.0) < 0.75 or bool(a.get("manualVerificationRequired")))
    ]
    return {"critical": critical, "warning": warning, "review": review}
