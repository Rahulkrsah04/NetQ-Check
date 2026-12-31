"""
Top-level Python Declaration Parser & Manual Correction helper (Phase 10C).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .evidence_mapper import build_declaration_record, resolve_field_evidence
from .field_extractors import (
    extract_batch_number,
    extract_consumer_care,
    extract_country_of_origin,
    extract_dates,
    extract_manufacturer,
    extract_mrp,
    extract_net_quantity,
    extract_product_name_and_brand,
    extract_unit_sale_price,
)
from .noise_guard import assess_declaration_value_quality
from .confidence_evidence import collect_identity_lines, expiry_context_strength
from .value_evidence import exact_value_support
from .region_evidence import verified_date_pair, verified_promo_quantity

ALL_DECLARATION_FIELDS = (
    "productName",
    "brand",
    "netQuantity",
    "mrp",
    "unitSalePrice",
    "manufacturer",
    "manufactureDate",
    "expiryDate",
    "consumerCare",
    "batchNumber",
    "countryOfOrigin",
)


def _finalize_standard_field(
    *,
    field_key: str,
    extracted: Dict[str, Any],
    lines: Optional[List[Dict[str, Any]]],
    bbox_matcher: Any,
    source_image_id: str,
    source_image_type: str,
    not_detected_remark: str,
    multi_line_bbox: bool = False,
    force_manual_review: bool = False,
    context_strength: float = 0.0,
) -> Dict[str, Any]:
    val = extracted.get("value")
    orig = extracted.get("originalValue")
    conf = float(extracted.get("confidence") or 0.0)

    if extracted.get("rejectedAsNoise"):
        return build_declaration_record(
            value=None,
            original_value=orig,
            confidence=0.0,
            source_image_id=source_image_id,
            source_image_type=source_image_type,
            bounding_box=None,
            manual_verification_required=False,
            rejected_as_noise=True,
            rejection_reason=extracted.get("rejectionReason") or "rejected_as_noise",
            remarks=f"Rejected noisy OCR fragment ({extracted.get('rejectionReason') or 'noise'})",
        )

    if not val:
        return build_declaration_record(
            value=None,
            original_value=orig,
            confidence=0.0,
            source_image_id=source_image_id,
            source_image_type=source_image_type,
            bounding_box=None,
            manual_verification_required=bool(force_manual_review or extracted.get("manualVerificationRequired")),
            remarks=extracted.get("notDetectedReason") or not_detected_remark,
        )

    bbox, line_conf = resolve_field_evidence(lines, bbox_matcher, multi_line=multi_line_bbox)
    eff_conf = round(min(conf, line_conf), 4) if line_conf is not None else (min(conf, .69) if lines and field_key in {"productName", "brand", "manufacturer"} else conf)
    confidence_evidence = None
    region = extracted.get("regionEvidence")
    if region:
        # The field validator has checked actual region agreement and context.
        # Keep raw score metadata instead of using an unrelated line average.
        bbox = {**region["bbox"], "isRealCoordinate": True, "matchedLineCount": 1}
        eff_conf = conf
        confidence_evidence = {k:v for k,v in region.items() if k != "bbox"}
    # A low average on a long line may be caused by unreadable neighbouring
    # characters. Use the score of the exact extracted declaration, capped by
    # its parser score; keep explicit ambiguity and correction guards below.
    direct = exact_value_support(field_key, val, lines)
    if direct and not (force_manual_review or extracted.get("manualVerificationRequired") or extracted.get("uncertainCorrection")):
        supported = round(min(conf, direct["confidence"]), 4)
        if supported > eff_conf:
            confidence_evidence = {
                "method": "exact_value_ocr_evidence",
                "originalConfidence": eff_conf,
                "supportingConfidence": direct["confidence"],
                "matchedText": direct["matchedText"],
            }
            eff_conf = supported
    if context_strength and line_conf is not None and .55 <= eff_conf < .75:
        supported_conf = round(min(conf, eff_conf + (1 - eff_conf) * context_strength), 4)
        if supported_conf >= .75:
            confidence_evidence = {
                "method": "validated_printed_date_context",
                "originalConfidence": eff_conf,
                "contextStrength": context_strength,
            }
            eff_conf = supported_conf
    quality = assess_declaration_value_quality(field_key, val, eff_conf)
    if not quality["isValid"]:
        return build_declaration_record(
            value=None,
            original_value=orig or val,
            confidence=0.0,
            source_image_id=source_image_id,
            source_image_type=source_image_type,
            bounding_box=None,
            manual_verification_required=False,
            rejected_as_noise=True,
            rejection_reason=quality["reason"],
            remarks=f"Rejected noisy OCR fragment ({quality['reason']})",
        )

    needs_review = bool(
        force_manual_review
        or extracted.get("manualVerificationRequired")
        or extracted.get("uncertainCorrection")
        or quality["needsReview"]
        or (eff_conf < 0.75)
    )
    return build_declaration_record(
        value=val,
        original_value=orig or val,
        confidence=eff_conf,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        bounding_box=bbox,
        manual_verification_required=needs_review,
        rejection_reason=quality.get("reason"),
        remarks="Extracted from label — manual review recommended" if needs_review else "Extracted from label",
        extra={"confidenceEvidence": confidence_evidence} if confidence_evidence else None,
    )


def parse_ocr_declarations(
    raw_text: str,
    lines: Optional[List[Dict[str, Any]]] = None,
    source_image_id: str = "IMG-01",
    source_image_type: str = "Front Label",
) -> Dict[str, Any]:
    """
    Parse all 10 Legal Metrology declarations from OCR raw_text + line bounding boxes.
    Preserves original OCR values, coordinates, rejection reasons, and manual-review flags.
    """
    raw_transcript = raw_text if isinstance(raw_text, str) else ""
    text = raw_transcript
    # Supplemental value-region reads are retained in the audit transcript,
    # but must not influence unrelated generic extractors before validation.
    for row in reversed(lines or []):
        if row.get("source") not in ("focused_date", "focused_quantity"):
            continue
        tail = str(row.get("text") or "").strip()
        if tail and text.rstrip().endswith("\n" + tail):
            text = text.rstrip()[:-len(tail)].rstrip()

    name_res = extract_product_name_and_brand(text, source_image_type)
    qty_res = extract_net_quantity(text)
    mrp_res = extract_mrp(text)
    mfg_res = extract_manufacturer(text)
    dates_res = extract_dates(text)
    # Isolated, repeated readings take priority over a mixed-column fallback.
    pair = verified_date_pair(lines, text, dates_res)
    if pair:
        dates_res = pair
    elif any(row.get("source") == "focused_date" for row in lines or []):
        # The re-read did not independently settle the dates. A weak
        # cross-column fallback must not silently become a green certainty.
        for key, value in dates_res.items():
            if value.get("value") and not re.match(r"\s*(?:pkg|mfg|mfd|packed|pkd|date\s*of|expiry|exp|best\s*before|use\s*by)\b",str(value.get("originalValue") or ""),re.I):
                value["manualVerificationRequired"] = True
    qty_verified = verified_promo_quantity(lines, text)
    if qty_verified and (not qty_res.get("value") or qty_res.get("uncertainCorrection")):
        qty_res = qty_verified
    care_res = extract_consumer_care(text)
    batch_res = extract_batch_number(text)
    country_res = extract_country_of_origin(text)
    usp_res = extract_unit_sale_price(text)

    # Product Name & Brand
    prod_val = name_res["productName"].get("value")
    prod_pieces = [part.strip().lower() for part in (name_res["productName"].get("originalValue") or prod_val or "").splitlines() if part.strip()]
    prod_field = _finalize_standard_field(
        field_key="productName",
        extracted=name_res["productName"],
        lines=lines,
        bbox_matcher=lambda line: any(part in line.lower() for part in prod_pieces),
        multi_line_bbox=True,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Product name not detected clearly",
    )
    # Transient real OCR excerpts, consumed by cross-label fusion. They do not
    # change any extracted value or OCR bounding box.
    prod_field["identityEvidence"] = collect_identity_lines(lines, prod_field.get("originalValue") or "")
    brand_val = name_res["brand"].get("value")
    brand_field = _finalize_standard_field(
        field_key="brand",
        extracted=name_res["brand"],
        lines=lines,
        bbox_matcher=brand_val or prod_val or "",
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Brand not detected clearly",
    )

    # Net Quantity
    qty_matcher = (
        re.compile(re.escape(qty_res["originalValue"]), re.IGNORECASE)
        if qty_res.get("originalValue")
        else re.compile(r"net\s*(?:qty|quantity|wt|weight|vol|volume)", re.IGNORECASE)
    )
    qty_field = _finalize_standard_field(
        field_key="netQuantity",
        extracted=qty_res,
        lines=lines,
        bbox_matcher=qty_matcher,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Net Quantity not detected in provided image",
    )

    # MRP
    mrp_matcher = re.compile(r"m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price|₹|rs\.?", re.IGNORECASE)
    mrp_bbox, mrp_line_conf = (
        resolve_field_evidence(lines, mrp_matcher)
        if (mrp_res["packageMRP"] or mrp_res["isAmbiguous"])
        else (None, None)
    )
    if mrp_res["packageMRP"]:
        mrp_eff_conf = (
            round(min(float(mrp_res["confidence"] or 0.0), mrp_line_conf), 4)
            if mrp_line_conf is not None
            else mrp_res["confidence"]
        )
        mrp_evidence = None
        direct = exact_value_support("mrp", mrp_res["packageMRP"], lines)
        if direct and not (mrp_res["isAmbiguous"] or mrp_res["uncertainCorrection"]):
            supported = round(min(float(mrp_res["confidence"]), direct["confidence"]), 4)
            if supported > mrp_eff_conf:
                mrp_evidence = {
                    "method": "exact_value_ocr_evidence",
                    "originalConfidence": mrp_eff_conf,
                    "supportingConfidence": direct["confidence"],
                    "matchedText": direct["matchedText"],
                }
                mrp_eff_conf = supported
        mrp_quality = assess_declaration_value_quality("mrp", mrp_res["packageMRP"], mrp_eff_conf)
        if not mrp_quality["isValid"]:
            mrp_field = build_declaration_record(
                value=None,
                original_value=mrp_res["originalValue"] or mrp_res["packageMRP"],
                confidence=0.0,
                source_image_id=source_image_id,
                source_image_type=source_image_type,
                bounding_box=None,
                rejected_as_noise=True,
                rejection_reason=mrp_quality["reason"],
                remarks=f"Rejected malformed MRP ({mrp_quality['reason']})",
            )
        else:
            needs_mrp_review = bool(
                mrp_res["isAmbiguous"]
                or mrp_res["uncertainCorrection"]
                or mrp_quality["needsReview"]
                or (float(mrp_eff_conf or 0.0) < 0.75)
            )
            mrp_field = build_declaration_record(
                value=mrp_res["packageMRP"],
                original_value=mrp_res["originalValue"] or mrp_res["packageMRP"],
                confidence=mrp_eff_conf,
                source_image_id=source_image_id,
                source_image_type=source_image_type,
                bounding_box=mrp_bbox,
                manual_verification_required=needs_mrp_review,
                rejection_reason=mrp_quality.get("reason"),
                remarks=mrp_res["remarks"],
                extra={
                    "onlineSellingPrice": mrp_res["onlineSellingPrice"],
                    "isAmbiguous": mrp_res["isAmbiguous"],
                    **({"confidenceEvidence": mrp_evidence} if mrp_evidence else {}),
                },
            )
    else:
        mrp_field = build_declaration_record(
            value=None,
            original_value=mrp_res["originalValue"],
            confidence=mrp_res["confidence"] if mrp_res["isAmbiguous"] else 0.0,
            source_image_id=source_image_id,
            source_image_type=source_image_type,
            bounding_box=mrp_bbox,
            manual_verification_required=bool(mrp_res["isAmbiguous"]),
            remarks=mrp_res["remarks"],
            extra={
                "onlineSellingPrice": mrp_res["onlineSellingPrice"],
                "isAmbiguous": mrp_res["isAmbiguous"],
            },
        )

    # Remaining fields
    usp_field = _finalize_standard_field(
        field_key="unitSalePrice",
        extracted=usp_res,
        lines=lines,
        bbox_matcher=re.compile(r"unit\s*sale\s*price|u\.?s\.?p\.?|per\s*100|\/\s*(?:kg|g|ml|l)", re.IGNORECASE),
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Unit Sale Price not detected",
    )

    mfg_first = (mfg_res.get("value") or "").split(",")[0].strip()
    mfg_matcher = (
        re.compile(re.escape(mfg_first[:24]), re.IGNORECASE)
        if mfg_first
        else re.compile(r"mfd|mfg|manufactured|packed|pvt|ltd", re.IGNORECASE)
    )
    mfg_field = _finalize_standard_field(
        field_key="manufacturer",
        extracted=mfg_res,
        lines=lines,
        bbox_matcher=mfg_matcher,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Manufacturer not detected in provided image",
        multi_line_bbox=True,
    )

    mfg_date_res = dates_res["manufactureDate"]
    mfg_date_matcher = (
        re.compile(re.escape(mfg_date_res["value"]).replace(r"\/", r"[\/.\-]?").replace(r"\-", r"[\/.\-]?"), re.IGNORECASE)
        if mfg_date_res.get("value")
        else re.compile(r"mfg|mfd|packed|pkd|date\s*of", re.IGNORECASE)
    )
    mfg_date_field = _finalize_standard_field(
        field_key="manufactureDate",
        extracted=mfg_date_res,
        lines=lines,
        bbox_matcher=mfg_date_matcher,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Manufacturing date not detected",
    )

    exp_date_res = dates_res["expiryDate"]
    exp_date_matcher = (
        re.compile(re.escape(exp_date_res["value"]).replace(r"\/", r"[\/.\-]?").replace(r"\-", r"[\/.\-]?"), re.IGNORECASE)
        if exp_date_res.get("value")
        else re.compile(r"best\s*before|use\s*by|exp|expiry", re.IGNORECASE)
    )
    exp_date_field = _finalize_standard_field(
        field_key="expiryDate",
        extracted=exp_date_res,
        lines=lines,
        bbox_matcher=exp_date_matcher,
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Expiry date not detected",
        context_strength=expiry_context_strength(exp_date_res, mfg_date_res),
    )

    care_field = _finalize_standard_field(
        field_key="consumerCare",
        extracted=care_res,
        lines=lines,
        bbox_matcher=re.compile(r"consumer|customer|helpline|toll\s*free|care|@|1800", re.IGNORECASE),
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Consumer care not detected",
        multi_line_bbox=True,
    )

    batch_field = _finalize_standard_field(
        field_key="batchNumber",
        extracted=batch_res,
        lines=lines,
        bbox_matcher=re.compile(r"batch|lot\s*no|b\.?\s*no", re.IGNORECASE),
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Batch / Lot number not detected",
    )

    country_field = _finalize_standard_field(
        field_key="countryOfOrigin",
        extracted=country_res,
        lines=lines,
        bbox_matcher=re.compile(r"country\s*of\s*origin|made\s*in|product\s*of", re.IGNORECASE),
        source_image_id=source_image_id,
        source_image_type=source_image_type,
        not_detected_remark="Country of origin not detected",
    )

    return {
        "rawOCRText": raw_transcript,
        "productName": prod_field,
        "brand": brand_field,
        "netQuantity": qty_field,
        "mrp": mrp_field,
        "unitSalePrice": usp_field,
        "manufacturer": mfg_field,
        "manufactureDate": mfg_date_field,
        "expiryDate": exp_date_field,
        "consumerCare": care_field,
        "batchNumber": batch_field,
        "countryOfOrigin": country_field,
    }


def apply_manual_correction(
    field_record: Dict[str, Any],
    corrected_value: str,
    inspector_note: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Apply an inspector's manual correction while preserving originalValue (original OCR text)
    and clearing manualVerificationRequired only when a non-empty value is supplied.
    """
    updated = dict(field_record or {})
    cleaned = str(corrected_value or "").strip()
    if not cleaned:
        raise ValueError("Corrected declaration value cannot be empty.")

    if "originalValue" not in updated or updated["originalValue"] is None:
        updated["originalValue"] = updated.get("value")

    updated["value"] = cleaned
    updated["status"] = "DETECTED"
    updated["confidence"] = round(max(float(updated.get("confidence") or 0.0), 0.85), 4)
    updated["manualOverride"] = True
    updated["manualVerificationRequired"] = False
    updated["rejectedAsNoise"] = False
    updated["rejectionReason"] = None
    updated["remarks"] = inspector_note or "Manually verified / corrected by inspector"
    return updated
