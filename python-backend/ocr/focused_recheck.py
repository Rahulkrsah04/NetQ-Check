"""Small, evidence-preserving re-reads for sparse package text.

No product-specific coordinates or expected values: all crops are derived from
the OCR boxes already present in the current, upright image.
"""
from __future__ import annotations

import re
from datetime import date
import numpy as np
from PIL import Image, ImageOps, ImageFilter
from parser.field_extractors import RECOGNIZED_BRAND_RE, COMMODITY_KEYWORD_RE, extract_product_name_and_brand


def _box(row, w, h):
    b = row.get("bbox") or {}
    return tuple(round(float(b.get(k, 0)) * s / 100)
                 for k, s in (("x", w), ("y", h), ("width", w), ("height", h)))


def _read(im, box, transform, run, source, **meta):
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)
    if x1-x0 < 20 or y1-y0 < 12:
        return []
    processed = transform(im.crop((x0, y0, x1, y1)))
    pad = 20
    padded = ImageOps.expand(processed, border=pad, fill=255)
    _, rows = run(np.asarray(padded), 7)
    result = []
    for row in rows:
        if not row.get("text", "").strip():
            continue
        # The re-read is evidence from this actual cropped region. For
        # deskewed pixels use the original crop bounds, not transformed boxes.
        result.append({**row, "source": source, **meta, "bbox": {
            "x": round(100*x0/im.width, 2), "y": round(100*y0/im.height, 2),
            "width": round(100*(x1-x0)/im.width, 2),
            "height": round(100*(y1-y0)/im.height, 2)}})
    return result


def _white_letters(crop, threshold, scale):
    out = crop.point(lambda x: 0 if x > threshold else 255)
    if scale != 1:
        out = out.resize((max(1, int(out.width*scale)), max(1, int(out.height*scale))), Image.Resampling.LANCZOS)
    return out


def _words(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _score(row):
    return float(row.get("confidence") or 0)


def recover_front_identity(src, rows, run):
    """Recover the actual logo plus commodity line, not an inferred brand."""
    if not rows or src is None or not src.size:
        return []
    text = "\n".join(row.get("text", "") for row in rows)
    parsed = extract_product_name_and_brand(text, "Front Label")
    title = parsed["productName"]
    if not title.get("value") or not COMMODITY_KEYWORD_RE.search(title["value"]):
        return []
    original = str(title.get("originalValue") or "").splitlines()
    brand = parsed["brand"].get("value")
    commodity = title["value"]
    if brand and commodity.lower().startswith(brand.lower()+" ") and len(original)==2:
        commodity = commodity[len(brand):].strip()
        observed_logo = [r for r in rows if _words(r.get("text",""))==_words(brand)]
        observed_title = [r for r in rows if _words(r.get("text",""))==_words(commodity)]
        if any(_score(r)>=.75 for r in observed_logo) and any(_score(r)>=.75 for r in observed_title):
            return []
    elif len(original)!=1 or brand:
        return []
    anchor = next((r for r in rows if r.get("text", "").strip() == original[-1].strip() and _score(r) >= .40), None)
    if not anchor:
        return []
    im = Image.fromarray(src)
    x, y, w, h = _box(anchor, *im.size)
    if w < im.width*.15 or not im.height*.012 <= h <= im.height*.10:
        return []
    target = _words(commodity)
    # A high-contrast white-on-dark word may be split by an outline. Try
    # bounded thresholds on the original small crop only.
    tbox = (x-round(.04*w), y-round(.18*h), x+w+round(.075*w), y+round(1.32*h))
    lbox = (x-round(.23*w), y-round(4.15*h), x+w+round(.23*w), y-round(1.10*h))
    title_reads, brand_reads = [], []
    for threshold, scale in ((195, 1), (210, .5), (195, .5), (210, 1)):
        title_reads.extend(_read(im, tbox, lambda c,t=threshold,s=scale:_white_letters(c,t,s), run, "focused_identity"))
        if any(_score(r) >= .85 and _words(r["text"]) == target for r in title_reads):
            break
    good_titles = [r for r in title_reads if _words(r["text"]) == target and _score(r) >= .75]
    if not good_titles:
        return []
    for threshold, scale in ((210, 1), (210, .5), (135, .5), (135, 1), (165, 1)):
        brand_reads.extend(_read(im, lbox, lambda c,t=threshold,s=scale:_white_letters(c,t,s), run, "focused_identity"))
        if any(RECOGNIZED_BRAND_RE.fullmatch(r["text"].strip()) and _score(r) >= .85 for r in brand_reads):
            break
    good_brands = [r for r in brand_reads if RECOGNIZED_BRAND_RE.fullmatch(r["text"].strip()) and _score(r) >= .50]
    if not good_brands or len({_words(r["text"]) for r in good_brands}) != 1 or (brand and _words(brand)!=_words(good_brands[0]["text"])):
        return []
    return [max(good_brands,key=_score), max(good_titles,key=_score)]


def date_digits(text):
    """Only six/eight observed digits and date separators, never letter guesses."""
    m = re.fullmatch(r"\s*(\d{2})[./\-\s]?(\d{2})[./\-\s]?(\d{2}|\d{4})[.,\s]*", text)
    if not m:
        return None
    a,b,c = m.groups()
    try:
        date(int(c)+(2000 if len(c)==2 else 0), int(b), int(a))
    except ValueError:
        return None
    return "-".join((a,b,c))


def _dot_crop(crop, scale, variant):
    u = crop.resize((crop.width*scale, crop.height*scale), Image.Resampling.BICUBIC)
    if variant.startswith("shear"):
        shear = float(variant[5:])
        u = ImageOps.autocontrast(u, cutoff=1)
        u = u.transform(u.size, Image.Transform.AFFINE,
                        (1,-shear,shear*u.height,0,1,0), Image.Resampling.BICUBIC, fillcolor=255)
    if variant.startswith("blackhat"):
        threshold = int(variant[8:])
        bg = u.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.MinFilter(15))
        diff = np.asarray(bg,dtype=np.int32)-np.asarray(u,dtype=np.int32)
        return Image.fromarray(np.where(diff>threshold,0,255).astype("uint8")).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    g = ImageOps.autocontrast(u, cutoff=1)
    return ImageOps.invert(ImageOps.invert(g.filter(ImageFilter.MinFilter(3))).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3)))


def recover_date_rows(src, rows, run):
    """Only re-read two separate, adjacent date rows already found in a value ROI."""
    if src is None or not src.size:
        return []
    im = Image.fromarray(src)
    roi = [(r, date_digits(r.get("text", ""))) for r in rows if r.get("source")=="dot_matrix_roi"]
    roi = [(r,v) for r,v in roi if v and _score(r) >= .35]
    groups = []
    for r,v in sorted(roi,key=lambda rv:_box(rv[0],*im.size)[1]):
        x,y,w,h = _box(r,*im.size)
        if h <= 0 or w < 25:
            continue
        if groups and abs(y-groups[-1][0][2]) < .65*h:
            groups[-1].append((r,x,y,w,h,v))
        else:
            groups.append([(r,x,y,w,h,v)])
    if len(groups) != 2 or any(len({v for *_,v in g})!=1 for g in groups):
        return []
    chosen = [max(g,key=lambda item:_score(item[0])) for g in groups]
    (_,x0,y0,w0,h0,v0),(_,x1,y1,w1,h1,v1) = chosen
    if abs(x0-x1) > .3*max(w0,w1) or not .75*min(h0,h1) <= y1-y0 <= 2.5*max(h0,h1):
        return []
    def cal(v):
        d,m,year = v.split("-")
        return date(int(year)+(2000 if len(year)==2 else 0),int(m),int(d))
    if cal(v0) >= cal(v1):
        return []
    results = []
    for index,(r,x,y,w,h,v) in enumerate(chosen):
        box = (x-round(.09*w), y-round(.22*h), x+w+round(.17*w), y+h+round(.10*h))
        for scale,variant in ((2,"dots"),(3,"dots"),(2,"blackhat30"),(2,"shear0.45"),(3,"shear0.18")):
            results.extend(_read(im,box,lambda c,s=scale,v=variant:_dot_crop(c,s,v),run,"focused_date",dateRow=index,variant=f"{scale}:{variant}"))
        # A tighter crop removes fragments of the next printed row.
        tight = (x-round(.06*w), y-round(.28*h), x+w+round(.10*w), y+h)
        for scale, variant in ((2,"blackhat30"),(3,"shear0.18")):
            results.extend(_read(im,tight,lambda c,s=scale,v=variant:_dot_crop(c,s,v),run,"focused_date",dateRow=index,variant=f"tight:{scale}:{variant}"))
    # A package total is sometimes printed above the two date rows. Re-read
    # only a nearby line whose OCR actually contains a leading strong amount.
    for r in rows:
        words = r.get("wordEvidence") or []
        if not words or not re.fullmatch(r"[1-9]\d{1,4}", str(words[0].get("text",""))) or float(words[0].get("confidence") or 0)<.75:
            continue
        x,y,w,h = _box(r,*im.size)
        if not 1.5*h0 <= y0-y <= 5*h0 or abs(x-x0)>.3*w0 or w<1.35*w0 or h>1.6*h0:
            continue
        box = (x-round(.07*w),y-round(.30*h),x+w+round(.12*w),y+h+round(.35*h))
        for scale,variant in ((2,"dots"),(3,"dots"),(2,"blackhat22")):
            results.extend(_read(im,box,lambda c,s=scale,v=variant:_dot_crop(c,s,v),run,"focused_quantity",variant=f"{scale}:{variant}"))
        offset = max(1,round(h*.05))
        shifted = (box[0],box[1]+offset,box[2],box[3]+offset)
        for scale in (2,3):
            results.extend(_read(im,shifted,lambda c,s=scale:_dot_crop(c,s,"dots"),run,"focused_quantity",variant=f"shifted:{scale}:dots"))
        break
    return results
