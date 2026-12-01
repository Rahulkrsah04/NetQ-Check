"""
NetQ Check — Phase 10F: Python Legal Metrology Compliance Engine
"""

from .applicability import determine_rule_applicability
from .assessment_engine import evaluate_compliance
from .result_schema import (
    build_requirement_assessment,
    calculate_summary_stats,
    classify_issues,
    determine_overall_compliance_status,
)
from .rule_registry import PRODUCT_CATEGORIES, RULE_SET_VERSION, RULES_REPOSITORY, get_rule_by_id, get_rule_set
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

__all__ = [
    "PRODUCT_CATEGORIES",
    "RULES_REPOSITORY",
    "RULE_SET_VERSION",
    "build_requirement_assessment",
    "calculate_summary_stats",
    "classify_issues",
    "determine_overall_compliance_status",
    "determine_rule_applicability",
    "evaluate_compliance",
    "get_rule_by_id",
    "get_rule_set",
    "validate_address",
    "validate_date",
    "validate_manual_review",
    "validate_mrp",
    "validate_phone",
    "validate_presence",
    "validate_quantity",
    "validate_text",
    "validate_usp",
]
