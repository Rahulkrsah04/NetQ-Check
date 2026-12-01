"""
NetQ Check — Phase 10C: Python Declaration Parser Package
Regex & rule-based extraction of Legal Metrology declarations from OCR output,
with noise rejection, evidence preservation, manual-review flags, and multi-image fusion.
"""

from .declaration_parser import ALL_DECLARATION_FIELDS, apply_manual_correction, parse_ocr_declarations
from .evidence_mapper import build_declaration_record, resolve_field_bbox
from .field_extractors import (
    extract_consumer_care,
    extract_country_of_origin,
    extract_dates,
    extract_manufacturer,
    extract_mrp,
    extract_net_quantity,
    extract_product_name_and_brand,
    extract_unit_sale_price,
)
from .fusion import fuse_multi_image_declarations, normalize_for_equivalence
from .noise_guard import assess_declaration_value_quality, is_non_price_identifier, safe_contextual_clean

__all__ = [
    "ALL_DECLARATION_FIELDS",
    "apply_manual_correction",
    "assess_declaration_value_quality",
    "build_declaration_record",
    "extract_consumer_care",
    "extract_country_of_origin",
    "extract_dates",
    "extract_manufacturer",
    "extract_mrp",
    "extract_net_quantity",
    "extract_product_name_and_brand",
    "extract_unit_sale_price",
    "fuse_multi_image_declarations",
    "is_non_price_identifier",
    "normalize_for_equivalence",
    "parse_ocr_declarations",
    "resolve_field_bbox",
    "safe_contextual_clean",
]
