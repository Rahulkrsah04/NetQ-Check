"""Verify declarations from repeated OCR of individual physical print regions.

Confidence is a bounded evidence score, not an asserted OCR accuracy rate.
Unconfirmed digits and conflicting readings are never promoted.
"""
from __future__ import annotations
import re
from datetime import date


def _score(row):
    return float(row.get("confidence") or 0)


def _date(text):
    m = re.fullmatch(r"\s*(\d{2})[./\-\s]?(\d{2})[./\-\s]?(\d{2}|\d{4})[.,\s]*", str(text))
    if not m:
        return None
    d,mn,y = m.groups()
    try:
        day = date(int(y)+(2000 if len(y)==2 else 0),int(mn),int(d))
    except ValueError:
        return None
    return day,"-".join((d,mn,y))


def _overlaps(a,b):
    a,b = a.get("bbox") or {},b.get("bbox") or {}
    if not a or not b:
        return False
    for axis,size in (("x","width"),("y","height")):
        x,y = float(a[axis]),float(b[axis])
        u,v = float(a[size]),float(b[size])
        if min(x+u,y+v)-max(x,y)<.45*min(u,v):
            return False
    return True


def verified_date_pair(lines, raw_text, current):
    """Select the date pair within the isolated value column, rather than
    treating a cross-column misread as a later expiry date. Require a distinct
    physical row for each date, real printed anchors, and agreement between
    ROI and at least one focused full/partial-delimiter re-read."""
    if not lines or not re.search(r"\b(?:use\s*)?by\s*date\b|\bbest\s*before\b|\bexp(?:iry)?\s*date\b",raw_text,re.I):
        return None
    if not re.search(r"(?im)^\s*(?:(?:pkg|mfg|mfd|packed|pkd)\s*\.?\s*)?date\s*:?\s*$",raw_text):
        return None
    focused = [r for r in lines if r.get("source")=="focused_date" and r.get("dateRow") in (0,1)]
    roi = [r for r in lines if r.get("source")=="dot_matrix_roi"]
    results = []
    for idx in (0,1):
        rr = [r for r in focused if r["dateRow"]==idx]
        if not rr:
            return None
        baselines = [r for r in roi if _overlaps(r,rr[0]) and _date(r.get("text")) and _score(r)>=.35]
        keys = {_date(r["text"])[1] for r in baselines}
        if len(keys)!=1:
            return None
        key = next(iter(keys))
        agreeing = [r for r in rr if _date(r.get("text")) and _date(r["text"])[1]==key and _score(r)>=.30]
        if not agreeing or any(_date(r.get("text")) and _date(r["text"])[1]!=key and _score(r)>=.60 for r in rr):
            return None
        # At least one read with both printed separators, not an invented day.
        exact = [r for r in baselines + agreeing if re.fullmatch(r"\s*\d{2}[./-]\d{2}[./-]\d{2,4}[.,\s]*",r["text"])]
        if not exact:
            return None
        baseline = max(baselines,key=_score)
        best = max(agreeing,key=_score)
        strongest = max(_score(baseline),_score(best))
        # Repeated identical digits on a correctly isolated row, corroborated
        # by a valid separate date pair and headings, justify a bounded
        # field-evidence score. Do not change the raw Tesseract scores.
        if strongest < .50 or (_score(best)<.40 and len({r.get("variant") for r in agreeing})<2):
            return None
        score = round(min(.88, max(.75,strongest)),4)
        results.append({"value":key,"originalValue":max(exact,key=_score)["text"],
                        "confidence":score,"regionEvidence":{
                            "method":"isolated_date_row_consensus",
                            "originalOCRConfidence":_score(baseline),
                            "supportingOCRConfidence":_score(best),
                            "matchedText":[baseline["text"],best["text"]],
                            "bbox":best["bbox"]}})
    if _date(results[0]["value"])[0]>=_date(results[1]["value"])[0] or _overlaps(
        {"bbox":results[0]["regionEvidence"]["bbox"]},{"bbox":results[1]["regionEvidence"]["bbox"]}):
        return None
    # Never overwrite an independently explicit contradictory label.
    for key,new in zip(("manufactureDate","expiryDate"),results):
        old=current.get(key,{})
        if old.get("dateEvidence")=="explicit_label" and _date(old.get("value")) != _date(new["value"]):
            return None
        if key=="manufactureDate" and re.match(r"\s*(?:pkg|mfg|mfd|packed|pkd|date\s*of)\b",str(old.get("originalValue") or ""),re.I) and _date(old.get("value")) != _date(new["value"]):
            return None
    return dict(zip(("manufactureDate","expiryDate"),results))


def verified_promo_quantity(lines, raw_text):
    """Validate a dot-printed total with independently read sum components.
    Never interpret an isolated '9' as grams; require a real g on one term
    and an exact sum matching a separately high-confidence leading numeral."""
    if not lines or not any(r.get("source")=="focused_date" for r in lines):
        return None
    focused = [r for r in lines if r.get("source")=="focused_quantity"]
    if not focused:
        return None
    numerals, sums = [], []
    for r in lines:
        if not _overlaps(r,focused[0]):
            continue
        ws=r.get("wordEvidence") or []
        if ws and re.fullmatch(r"[1-9]\d{1,4}",str(ws[0].get("text",""))) and float(ws[0].get("confidence") or 0)>=.80:
            numerals.append((int(ws[0]["text"]), float(ws[0]["confidence"]), r))
        # Match only a printed arithmetic breakdown, not arbitrary numbers.
        if r.get("source")!="focused_quantity":
            continue
        m=re.search(r"(?<!\d)(\d{2,4})([g9])\s*\+\s*(\d{1,3})([g9])(?!\d)",r.get("text",""),re.I)
        if m and "g" in (m[2]+m[4]).lower() and _score(r)>=.35:
            sums.append((int(m[1])+int(m[3]),r))
    if len({a for a,_,_ in numerals})!=1 or len({a for a,_ in sums})!=1:
        return None
    amount,score,base=max(numerals,key=lambda x:x[1])
    total,support=max(sums,key=lambda x:_score(x[1]))
    if total!=amount or not any(row.get("source")=="focused_quantity" for _,_,row in numerals):
        return None
    return {"value":f"{amount} g","originalValue":base["text"],"confidence":round(min(.85,score),4),
            "regionEvidence":{"method":"printed_quantity_breakdown_consensus","originalOCRConfidence":score,
                              "supportingOCRConfidence":_score(support),"matchedText":[base["text"],support["text"]],
                              "bbox":support["bbox"]}}
