"""Evidence-bound label measurements, follow-up workflow and editable exports.

Measurements are screening estimates, never a substitute for a calibrated physical
font gauge or the applicable legal threshold. All data is scoped by the Flask routes.
"""
from __future__ import annotations

import io
import json
import math
import uuid
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from database.db import utc_now_iso
from persistence_service import get_database_manager, get_image_record

FOLLOWUP_STATUSES = ("OPEN", "UNDER_REVIEW", "CORRECTIVE_ACTION_REQUIRED", "RESOLVED")
DISCLAIMER = ("Preliminary screening only. OCR regions are not certified glyph measurements. "
              "Verify applicable rules, label dimensions, declarations and evidence manually before enforcement.")


def _audit(conn, actor, action, entity, metadata):
    conn.execute("""INSERT INTO audit_logs(audit_id,user_id,user_name,user_role,action,entity_type,
                  entity_id,metadata_json,timestamp) VALUES (?,?,?,?,?,?,?,?,?)""",
                 (f"AUD-{uuid.uuid4().hex[:16].upper()}", actor["uid"], actor["displayName"],
                  actor["role"], action, "SCAN", entity, json.dumps(metadata), utc_now_iso()))


def followup_for(scan_id):
    conn = get_database_manager().connect()
    try:
        row = conn.execute("SELECT * FROM inspection_followups WHERE scan_id=?", (scan_id,)).fetchone()
        if not row:
            return None
        return {"status": row["status"], "remarks": row["remarks"], "updatedBy": row["updated_by"],
                "updatedAt": row["updated_at"]}
    finally:
        conn.close()


def update_followup(detail, actor, status, remarks):
    if status not in FOLLOWUP_STATUSES or not isinstance(remarks, str) or not 1 <= len(remarks.strip()) <= 2000:
        raise ValueError("Choose a valid status and enter remarks (1–2000 characters).")
    sid = detail["scan"]["scanId"]
    with get_database_manager().transaction() as conn:
        old = conn.execute("SELECT status FROM inspection_followups WHERE scan_id=?", (sid,)).fetchone()
        if actor["role"] == "INSPECTOR" and (old or status != "OPEN"):
            raise PermissionError("Only a supervisor or administrator may update an existing follow-up.")
        if not old and status != "OPEN":
            raise ValueError("Open a follow-up before changing its status.")
        if not old and (detail.get("assessment") or {}).get("overallStatus") == "COMPLIANT":
            raise ValueError("Open follow-ups for inspections requiring review or marked non-compliant.")
        conn.execute("""INSERT INTO inspection_followups(scan_id,status,remarks,updated_by,updated_at)
                        VALUES (?,?,?,?,?) ON CONFLICT(scan_id) DO UPDATE SET status=excluded.status,
                        remarks=excluded.remarks,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                     (sid, status, remarks.strip(), actor["uid"], utc_now_iso()))
        _audit(conn, actor, "FOLLOWUP_UPDATED", sid, {"fromStatus": old["status"] if old else None,
               "toStatus": status, "remarks": remarks.strip()})
    return followup_for(sid)


def followup_counts(owner_uid=None):
    conn = get_database_manager().connect()
    try:
        sql = """SELECT f.status, COUNT(*) AS n FROM inspection_followups f
                 JOIN scans s ON s.scan_id=f.scan_id"""
        rows = conn.execute(sql + (" WHERE s.user_id=?" if owner_uid else "") + " GROUP BY f.status",
                            (owner_uid,) if owner_uid else ()).fetchall()
        counts = dict.fromkeys(FOLLOWUP_STATUSES, 0)
        counts.update({row["status"]: row["n"] for row in rows})
        return counts
    finally:
        conn.close()


def _source_image(detail, image_id):
    # Require image membership in this exact inspection, never accept a caller-supplied path.
    return next((i for i in detail.get("images", []) if image_id in
                 (i.get("imageId"), i.get("logicalImageId")) and image_id), None)


def _image_gray(image_id):
    record = get_image_record(image_id)
    if not record:
        return None
    try:
        with Image.open(record["filePath"]) as original:
            if original.width * original.height > 40_000_000 or max(original.size) > 12000:
                return None
            # Match the storage raster rather than implicitly scaling or rotating the original.
            return np.asarray(original.convert("L"))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def set_calibration(detail, actor, image_id, pixels, mm):
    image = _source_image(detail, image_id)
    if not image:
        raise ValueError("Select an evidence image attached to this inspection.")
    try:
        px, millimetres = float(pixels), float(mm)
    except (TypeError, ValueError):
        raise ValueError("Enter numeric reference dimensions.") from None
    if not (math.isfinite(px) and math.isfinite(millimetres) and px >= 10 and 0.1 <= millimetres <= 10000):
        raise ValueError("Reference must be at least 10 pixels and 0.1–10000 mm.")
    gray = _image_gray(image["imageId"])
    if gray is None or px > gray.shape[0]:
        raise ValueError("Reference exceeds the original image height or the image cannot be read.")
    with get_database_manager().transaction() as conn:
        conn.execute("""INSERT INTO image_calibrations(image_id,reference_pixels,reference_mm,updated_by,updated_at)
                        VALUES (?,?,?,?,?) ON CONFLICT(image_id) DO UPDATE SET reference_pixels=excluded.reference_pixels,
                        reference_mm=excluded.reference_mm,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                     (image["imageId"], px, millimetres, actor["uid"], utc_now_iso()))
        _audit(conn, actor, "FONT_CALIBRATION_SAVED", detail["scan"]["scanId"],
               {"imageId": image["imageId"], "referencePixels": px, "referenceMm": millimetres})


def _region_metrics(gray, region, confidence, rotation=0, calibration=None):
    result = {"heightPx": None, "estimatedRegionMm": None, "contrastSpread": None,
              "sharpness": None, "readability": "NEEDS_REVIEW", "flags": []}
    if gray is None or not isinstance(region, dict) or region.get("isRealCoordinate") is False:
        result["flags"].append("No usable OCR evidence region")
        return result
    h, w = gray.shape
    try:
        x, y, rw, rh = [float(region[k]) for k in ("x", "y", "width", "height")]
    except (KeyError, ValueError, TypeError):
        result["flags"].append("Invalid evidence coordinates")
        return result
    if not all(map(math.isfinite, (x,y,rw,rh))) or min(x,y) < 0 or min(rw,rh) <= 0 or x+rw > 100.05 or y+rh > 100.05:
        result["flags"].append("Invalid evidence coordinates")
        return result
    left, top = int(x*w/100), int(y*h/100)
    right, bottom = min(w, math.ceil((x+rw)*w/100)), min(h, math.ceil((y+rh)*h/100))
    roi = gray[top:bottom, left:right]
    if min(roi.shape) < 2:
        result["flags"].append("Evidence region too small")
        return result
    # OCR lines may include several glyphs or multiple lines. Report measured REGION height.
    height = rh*h/100 if rotation in (0,180) else rw*w/100
    result["heightPx"] = round(height, 2)
    sample = roi
    if max(sample.shape) > 1500:
        sample = cv2.resize(sample, None, fx=1500/max(sample.shape), fy=1500/max(sample.shape))
    percentiles = np.percentile(sample, [5,95])
    spread = float(percentiles[1]-percentiles[0])
    sharpness = float(cv2.Laplacian(sample, cv2.CV_64F).var())
    result.update(contrastSpread=round(spread,1), sharpness=round(sharpness,1))
    if height < 12: result["flags"].append("Small region in captured image")
    if spread < 35: result["flags"].append("Low local contrast")
    if sharpness < 25: result["flags"].append("Low local sharpness")
    if confidence is None or confidence < .65: result["flags"].append("Low or unavailable OCR confidence")
    if not result["flags"]: result["readability"] = "READABLE_SCREENING"
    if calibration and rotation in (0,180) and region.get("matchedLineCount") == 1:
        result["estimatedRegionMm"] = round(height * calibration["reference_mm"] / calibration["reference_pixels"], 3)
    else:
        result["flags"].append("Physical size requires same-plane calibration and a single OCR line")
    return result


def analyze_readability(detail):
    conn = get_database_manager().connect()
    try:
        rows = conn.execute("""SELECT c.* FROM image_calibrations c JOIN images i ON i.image_id=c.image_id
                               WHERE i.scan_id=?""", (detail["scan"]["scanId"],)).fetchall()
        calibrations = {r["image_id"]: dict(r) for r in rows}
    finally:
        conn.close()
    # Bound peak memory: process one raster at a time; unresolved fields remain review-only.
    declarations = detail.get("declarations", {})
    results = {}
    for image in detail.get("images", []):
        image_id = image["imageId"]
        gray = _image_gray(image_id)
        for field, declaration in declarations.items():
            source = _source_image(detail, declaration.get("sourceImageId"))
            if source is not image or declaration.get("isManualEdit") or declaration.get("rejectedAsNoise"):
                continue
            conf = declaration.get("confidence")
            result = _region_metrics(gray, declaration.get("imageRegion"),
                                    conf if isinstance(conf,(int,float)) else None,
                                    image.get("appliedRotation",0), calibrations.get(image_id))
            results[field] = {"field": field, "imageId": image_id, "confidence": conf, **result}
        del gray
    for field, declaration in declarations.items():
        if field not in results:
            results[field] = {"field": field, "heightPx": None, "estimatedRegionMm": None,
                              "contrastSpread": None, "sharpness": None, "readability":"NEEDS_REVIEW",
                              "confidence": None, "flags":["No reliable OCR coordinate for this field"]}
    return {"measurements": list(results.values()), "calibrations": calibrations, "disclaimer": DISCLAIMER}


def _safe_text(value):
    if value is None: return ""
    if isinstance(value,(dict,list)): value=json.dumps(value,ensure_ascii=False)
    # XML control characters are illegal; retain visible text and ordinary line breaks.
    return "".join(c for c in str(value) if ord(c)>=32 or c in "\n\r\t")[:30000]


def _thumbnail(image_id):
    record = get_image_record(image_id)
    if not record: return None
    try:
        with Image.open(record["filePath"]) as image:
            if image.width*image.height > 40_000_000: return None
            image.thumbnail((900, 650))
            buffer=io.BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=82)
            buffer.seek(0)
            return buffer
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def build_editable_report(detail, fmt):
    """Generate native Office documents from the persisted assessment, not client claims."""
    scan, assessment, product = detail["scan"], detail.get("assessment") or {}, detail.get("product") or {}
    overview = [("Inspection",scan["scanId"]),("Assessment",assessment.get("assessmentId")),
                ("Product",product.get("productName")),("Category",scan.get("category")),
                ("Status",assessment.get("overallStatus")),("Rule set",assessment.get("ruleSetVersion")),
                ("Scanned at",scan.get("createdAt")),("Inspected by",scan.get("scannedBy"))]
    followup = followup_for(scan["scanId"])
    overview += [("Follow-up status",followup["status"] if followup else "Not opened"),
                 ("Officer remarks",followup["remarks"] if followup else ""),("Notice",DISCLAIMER)]
    fields = [["Declaration","Extracted / corrected value","Original OCR","Confidence","Evidence image"]]
    for name,d in detail.get("declarations",{}).items():
        fields.append([name,d.get("value"),d.get("originalValue"),d.get("confidence"), d.get("sourceImageId")])
    checks = [["Requirement","Rule reference","Status","Finding","Evidence"]]
    for check in assessment.get("checks",[]):
        checks.append([check.get("requirementName") or check.get("ruleName") or check.get("requirementId"),
                       check.get("ruleReference"),check.get("status"),check.get("reason") or check.get("remarks"),
                       check.get("evidence")])
    metrics = [["Field","Region px","Estimated region mm","Contrast spread","Sharpness","Screening","Notes"]]
    for m in analyze_readability(detail)["measurements"]:
        metrics.append([m["field"],m["heightPx"],m["estimatedRegionMm"],m["contrastSpread"],
                        m["sharpness"],m["readability"],"; ".join(m["flags"])])
    evidence = [["Image ID","Label type","SHA256"]]+[[i["imageId"],i.get("imageType"),i.get("sha256")] for i in detail.get("images",[])]
    blocks = [("Overview",[["Field","Value"]]+overview),("Declarations",fields),("Compliance checks",checks),
              ("Readability screening",metrics),("Evidence inventory",evidence)]
    out=io.BytesIO()
    if fmt=="docx":
        from docx import Document
        from docx.shared import Inches
        doc=Document(); doc.add_heading("NetQ Check | Inspection screening report",0)
        for title,rows in blocks:
            doc.add_heading(title,level=1)
            table=doc.add_table(rows=0,cols=len(rows[0])); table.style="Light Shading Accent 1"
            for row in rows:
                for cell,value in zip(table.add_row().cells,row): cell.text=_safe_text(value)
        for image in detail.get("images",[])[:12]:
            doc.add_heading(_safe_text(image.get("imageType") or "Label evidence"),level=2)
            doc.add_paragraph(image["imageId"])
            thumb=_thumbnail(image["imageId"])
            if thumb: doc.add_picture(thumb,width=Inches(4.8))
            else: doc.add_paragraph("Original image unavailable.")
        doc.save(out)
    elif fmt=="xlsx":
        from openpyxl import Workbook
        from openpyxl.drawing.image import Image as SheetImage
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        wb=Workbook(); wb.remove(wb.active)
        for title,rows in blocks:
            ws=wb.create_sheet(title[:31]); ws.freeze_panes="A2"
            for ri,row in enumerate(rows,1):
                for ci,value in enumerate(row,1):
                    cell=ws.cell(ri,ci)
                    if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value): cell.value=value
                    else:
                        cell.value=_safe_text(value); cell.data_type="s" # no spreadsheet formulas from OCR
                    cell.alignment=Alignment(wrap_text=True,vertical="top")
                    if ri==1: cell.font=Font(bold=True,color="FFFFFF");cell.fill=PatternFill("solid",fgColor="0F766E")
                if ri>1: ws.row_dimensions[ri].height=36
            for ci in range(1,len(rows[0])+1): ws.column_dimensions[get_column_letter(ci)].width=35 if ci>1 else 29
            ws.auto_filter.ref=ws.dimensions
        ws=wb.create_sheet("Photographs")
        for index,image in enumerate(detail.get("images",[])[:12]):
            row=1+index*23; ws.cell(row,1,"Evidence: "+image["imageId"])
            thumb=_thumbnail(image["imageId"])
            if thumb:
                picture=SheetImage(thumb)
                scale=min(1,420/picture.width,340/picture.height)
                picture.width*=scale;picture.height*=scale;ws.add_image(picture,f"A{row+1}")
            else: ws.cell(row+1,1,"Original image unavailable")
        wb.save(out)
    else: raise ValueError("Unsupported editable format")
    out.seek(0); return out
