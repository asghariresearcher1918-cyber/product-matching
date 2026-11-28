"""THE single, shared implementation of the owner's product-reading rules, applied identically to EVERY category.
No per-category guessing: a product's PACK and SIZE are read from its own page, in this fixed order of trust:

  PACK (units per pack):
    1. the NAME                      (e.g. 'pack of 10', '2 x 5ml' -> 2, 'x 5', 'single mask' -> 1)
    2. the labelled Size/Pack/Quantity field on the page
    3. an explicit statement in the description  ('pack contains N', 'quantity: N', 'N x <unit>')
    4. the same, read off the product images (OCR sidecar)
  SIZE (volume / strength): the NAME first, then the labelled Size/Strength/Volume field, then the page text.

Related / recommended products are never read (page_facts already cuts them). Nothing is guessed; when the page does
not state a pack, PACK is blank (not invented). Used by build_site_v2 and category_export_v2 so the website and the
Excel always agree, and adding a new pharmacy needs no new code — it is read by these same rules.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_facts import page_text, labelled_fields, image_text
from pack_size import qty_from_name, single_pack, size_of

_UNIT_NOUN = (r"ice ?packs?|packs?|vials?|units?|pieces?|pcs|swabs?|wipes?|gloves?|pairs?|sheets?|dressings?|"
              r"plasters?|sachets?|rolls?|syringes?|needles?|cannulas?|applicators?|spatulas?|bibs?|aprons?|"
              r"gowns?|masks?|caps?|capsules?|drapes?|tips?|tablets?|bottles?|tubes?|ampoules?|amps?|strips?|blades?")

_DESC_PATS = [
    r"(?:this |each |per )?(?:pack|box|case|kit|bag|carton|pouch|tub|dispenser)\s+(?:contains?|of)[:\-\s]*(\d{1,4})\s*x?\b",
    r"\bcontains?[:\-\s]*(\d{1,4})\s*x\b",
    r"\b(?:pack size|pack quantity|quantity|qty|units? per (?:pack|box)|no\.? per (?:pack|box))[:\-\s]*(\d{1,4})\b",
    r"[\(\[]\s*(?:box|pack|case|tub)\s*(\d{1,4})\s*[\)\]]",                       # '( Box 10 )' / '[Pack 25]'
    r"\b(?:box|pack|case|tub)\s+(\d{1,4})\b(?!\s*(?:cm|mm|ml|l|g|kg|mcg|m|oz|in|x))",  # 'Box 100', 'Pack 25'
    r"\b(\d{1,4})\s*per\s*(?:box|pack|case)\b",                                   # '100 per box'
    r"\b(\d{1,4})\s*x\s*(?:" + _UNIT_NOUN + r")\b",
    r"\b(\d{1,4})\s*(?:" + _UNIT_NOUN + r")\s+per\s+(?:pack|box|case)\b",
    r"(?:pack of|box of|case of|roll of|set of)\s*(\d{1,4})\b",
]


def _pack_from_desc(text):
    t = text or ""
    for rx in _DESC_PATS:
        m = re.search(rx, t, re.I)
        if m and 1 <= int(m.group(1)) <= 100000:
            return str(int(m.group(1)))
    return ""


def _pack_from_field(key, val):
    """A labelled field value. A Pack/Quantity field's value is itself the count ('Pack size: 100' -> 100); a Size
    field may carry a count the same way the name does ('100 wipes', '1 x 5L')."""
    if not val:
        return ""
    pk = qty_from_name(val) or _pack_from_desc(val)
    if pk:
        return pk
    if key in ("pack", "pack size", "pack quantity", "quantity", "qty"):
        m = re.search(r"\b(\d{1,4})\b", val)              # a bare number in a pack/quantity field is the pack
        if m and 1 <= int(m.group(1)) <= 100000:
            return str(int(m.group(1)))
    return ""


# the actual selling-unit words a page may use — shown verbatim, never normalised to a generic 'pack' (owner rule).
# 'kit' is deliberately NOT a container here: 'First Aid Kit' is the product, not 'kit of N' (its item count is
# contents, read into the description, not a pack).
_CONTAINERS = ("box", "pack", "case", "carton", "roll", "set", "bag", "pouch", "tub", "dispenser",
               "sleeve", "tray", "canister", "bucket", "drum", "reel", "cassette")
_CONT_RX = "|".join(c + "(?:es|s)?" for c in _CONTAINERS)
_NOUN_RX = (r"pcs|pieces?|units?|wipes?|swabs?|sheets?|sachets?|tablets?|caps?|capsules?|gloves?|pairs?|strips?|"
            r"ampoules?|amps?|vials?|dressings?|plasters?|applicators?|spatulas?|syringes?|needles?|cannulas?|blades?")
_NESTED_RX = re.compile(r"\b(box|case|carton|drum)(?:es|s)?\b[^.\n]{0,18}?\b(\d{1,4})\s*(packs?|boxes?|strips?|cards?|sachets?|trays?)\b", re.I)


def _sing(w):
    w = w.lower()
    return w[:-2] if w.endswith("es") and w[:-2] in _CONTAINERS else (w[:-1] if w.endswith("s") else w)


def _unit_qty(text):
    """First packaging statement in text -> (qty, unit word as written). Keeps the real word (box/pack/case/roll…).
    A count never starts with 0 (so a shop code like '0063' is not a pack)."""
    if not text:
        return "", ""
    m = re.search(r"[\(\[]?\s*(" + _CONT_RX + r")\s*(?:of\s+)?([1-9]\d{0,3})\b", text, re.I)        # 'Box of 10' / '( Box 10 )'
    if m:
        return m.group(2), _sing(m.group(1))
    m = re.search(r"\b([1-9]\d{0,3})\s*(?:per|/)\s*(" + _CONT_RX + r")\b", text, re.I)              # '100 per box'
    if m:
        return m.group(1), _sing(m.group(2))
    m = re.search(r"\b([1-9]\d{0,3})\s*(" + _NOUN_RX + r")\b", text, re.I)                          # '100 wipes', '30 tablets'
    if m and int(m.group(1)) >= 2:
        return m.group(1), m.group(2).lower()
    return "", ""


_SOLD = re.compile(r"\b\d[\d,]*\s*sold\b|\bsold\s*:?\s*\d[\d,]*\b", re.I)   # 'N sold' = units sold, NOT the pack


def _clean_src(s):
    return _SOLD.sub(" ", s or "")                     # owner rule: the number next to 'sold' is irrelevant


def read_packaging(title, pid):
    """Owner rule: read the pack AND its real unit word from the product's own page. Returns (qty, unit, nested_note).
    The unit is the word the shop used (box/pack/case/roll/… or a content noun); '' when only a bare count is given.
    nested_note is set when the page states two levels (e.g. 'box of 20 packs') so it is never flattened silently.
    The number next to 'sold' (units already sold) is ignored everywhere."""
    # a KIT (first-aid kit, N-piece/N-person kit) or a single CONTAINER that merely HOLDS N (a blade remover /
    # removal / disposal box) is ONE unit; the 'N piece/person' or capacity 'holds 100' is contents/capacity, read
    # into the description, never the pack.
    is_kit = bool(re.search(r"first[\s-]*aid|\bkit\b|\bremover\b|\bremoval\b|disposal\s+(?:box|unit|container)", title or "", re.I))
    # 1. an explicit count in the NAME (skipped for a kit, whose name count is contents)
    if not is_kit:
        q, u = _unit_qty(title)
        if q:
            return q, u, ""
    else:
        return "1", "", ""        # a kit / single container is one unit; its N (contents or capacity) is not the pack
    txt = _clean_src(page_text(pid)) if pid else ""
    nested = ""
    if txt:
        mn = _NESTED_RX.search(txt)
        if mn:
            nested = f"{mn.group(1).lower()} of {mn.group(2)} {mn.group(3).lower()}"
        # 1b. the shop's own QUANTITY field 'Size: N' (e.g. MedFX shows 'Size: 1' = one unit) — a graded garment size
        # is written '(UK Size 14)' in brackets, so this colon form is the quantity, not a clothing size.
        m = re.search(r"\bsize\s*:\s*([1-9]\d{0,2})\b\s*(?=quickfind|sign\s*in|add\s*to|£|\n|$)", txt, re.I)
        if m:
            return m.group(1), "", nested
    if txt:
        # 2. the shop's packaging SLOT: '( Box 10 )' / '( Each )' — the actual unit field, high confidence
        m = re.search(r"[\(\[]\s*(each)\s*[\)\]]|[\(\[]\s*(" + _CONT_RX + r")\s*(?:of\s+)?(\d{1,4})\s*[\)\]]", txt, re.I)
        if m:
            return ("1", "", nested) if m.group(1) else (m.group(3), _sing(m.group(2)), nested)
        # 3. the authoritative 'this pack contains N' / 'box contains N' statement
        m = re.search(r"\b(?:this\s+|each\s+)?(?:pack|box|case|carton|bag|kit|pouch)\s+contains?\s*:?\s*([1-9]\d{0,3})\b", txt, re.I)
        if m:
            return m.group(1), "", nested
        # NOTE: a stated CAPACITY ('box will hold approximately 100 used blades') is NOT the pack — the product is one
        # box that HOLDS up to N. It is surfaced in the description (read_description), and the quantity stays 1/blank.
        # 4. a loose 'Box of N' / 'N wipes' in the body — but NOT inside an 'available in … or cases of N' options clause
        for mm in re.finditer(r"(.{0,22})((?:" + _CONT_RX + r")\s*(?:of\s+)?\d{1,4}|\d{1,4}\s*(?:" + _NOUN_RX + r"))", txt, re.I):
            if re.search(r"\bavailable\s+in\b|\balso\s+available\b|\bsingles?\s+or\b|\bor\s+(?:a\s+)?(?:box|case|pack|carton)\b", mm.group(1), re.I):
                continue
            qq, uu = _unit_qty(mm.group(2))
            if qq:
                return qq, uu, nested
    q = read_pack(title, pid)                     # 5. labelled field / description / OCR (number only)
    if q:
        return q, "", nested
    # 6. 'Each' / 'Single use' = a pack of 1 (owner rule), unless a number was stated above
    for src in ([title] if title else []) + ([txt] if txt else []):
        if re.search(r"[\(\[]\s*each\s*[\)\]]|\bsold\s+(?:each|singly|individually)\b|\bpriced\s+each\b|"
                     r"£\s*\d[\d.]*\s*each\b|\bsingle[\s-]*use\b", src, re.I):
            return "1", "", ""
    # 7. a kit with no stated pack is one unit (the single kit itself)
    if is_kit:
        return "1", "", ""
    return "", "", ""


def read_pack(title, pid):
    """Units per pack by the owner rule (name -> labelled field -> description -> image OCR). '' when not stated."""
    pk = qty_from_name(title)                              # 1. NAME (shared rule, same everywhere)
    if pk:
        return pk
    if pid:
        txt = page_text(pid)
        lf = labelled_fields(txt)
        for key in ("size", "pack size", "pack", "quantity", "qty", "pack quantity"):  # 2. labelled field
            if lf.get(key):
                pk = _pack_from_field(key, lf[key])
                if pk:
                    return pk
        pk = _pack_from_desc(txt)                          # 3. description / specifications
        if pk:
            return pk
        pk = _pack_from_desc(image_text(pid))              # 4. product image (OCR sidecar)
        if pk:
            return pk
        if single_pack(title) or single_pack(txt[:800]):   # an explicit 'single' = a pack of 1
            return "1"
        return ""
    return "1" if single_pack(title) else ""


_CODE_RX = re.compile(r"(?:quickfind\s*code|product\s*code|sku|item\s*code|\bcode)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-]{2,})", re.I)


def _page_codes(pid):
    """The shop's own product/SKU/QuickFind code(s) shown on the page, lower-cased for comparison."""
    if not pid:
        return set()
    txt = page_text(pid)
    codes = {m.group(1).lower() for m in _CODE_RX.finditer(txt)}
    lf = labelled_fields(txt)
    for k in ("sku", "product code", "quickfind code"):
        if lf.get(k):
            codes.add(re.sub(r"[^a-z0-9\-]", "", lf[k].lower()))
    return {c for c in codes if c}


def strip_shop_code(title, pid):
    """Remove a trailing number/code from the NAME only when it is the shop's own product code read from the page
    (owner rule). A trailing number that is a size / length / volume, or a blade number like 'No. 15C', is kept —
    it is not in the code field, so it stays. E.g. '… No. 15C (0221)' -> '… No. 15C' because the page says 'code: 0221'.
    """
    if not title:
        return title
    m = re.search(r"\s*[\(\[]?\s*([A-Za-z]{0,4}\d[A-Za-z0-9]*)\s*[\)\]]?\s*$", title)   # a trailing code-like token
    if not m:
        return title
    tail = re.sub(r"[^a-z0-9\-]", "", m.group(1).lower())
    if tail and tail in _page_codes(pid):
        return title[:m.start()].rstrip(" -–—([")
    return title


_NONSTERILE = re.compile(r"\bnon[\s-]*sterile\b", re.I)
_STERILE = re.compile(r"(?<!non[\s-])\bsterile\b", re.I)


def sterility(title, pid):
    """'Sterile' or 'Non-sterile' when the NAME or the product's own page states it (critical for surgical items);
    '' when neither does. Never guessed. Non-sterile is checked first so 'non-sterile' is not read as 'sterile'."""
    for src in (title or "", page_text(pid) if pid else ""):
        if not src:
            continue
        if _NONSTERILE.search(src):
            return "Non-sterile"
        if _STERILE.search(src):
            return "Sterile"
    return ""


def ensure_sterility(title, pid):
    """Keep sterile/non-sterile in the name, and ADD it from the page when the name omits it (owner rule: it must
    stay in the title we show). Returns the name unchanged if its sterility is already stated or the page is silent."""
    if not title or _NONSTERILE.search(title) or _STERILE.search(title):
        return title
    s = sterility("", pid)
    return f"{title} — {s}" if s else title


_DIM = re.compile(r"\b(\d{1,4}(?:\.\d+)?\s*(?:x|×|\*)\s*\d{1,4}(?:\.\d+)?(?:\s*(?:x|×)\s*\d{1,4}(?:\.\d+)?)?\s*"
                  r"(?:mm|cm|m|inch|in|\"))", re.I)


def _dim(text):
    m = _DIM.search(text or "")
    return re.sub(r"\s+", "", m.group(1)).replace("*", "x").replace("×", "x") if m else ""


def read_description(pid):
    """A short product description / contents read from the product's own page (owner rule: when a product is a
    single unit, what it CONTAINS belongs in the description, e.g. a first-aid kit's item list). '' when none."""
    if not pid:
        return ""
    txt = page_text(pid)
    # the pharmacy's own Product Description section (owner rule: for a product only one pharmacy lists, show the
    # description that pharmacy gave). Stop at the spec table / delivery / reviews that follow it.
    m = re.search(r"\b(?:product\s+description|product\s+information|about\s+this\s+product|key\s+features|description)\b"
                  r"[\s:–—-]*([A-Za-z0-9(“\"'].{40,700}?)(?=\b(?:specifications?|additional information|product details|"
                  r"more product info|delivery|returns|reviews?|you may also|form\s*:|fridge-?line|legal category|"
                  r"quickfind code|sign in for price)\b|$)", txt, re.I)
    if m:
        s = re.sub(r"\s+", " ", m.group(1)).strip()
        # drop empty-field boilerplate: 'Directions: Available on request', 'Ingredients: Available on request', etc.
        s = re.sub(r"\b(?:directions?|ingredients?|dosage|usage|storage|how to use|warnings?|cautions?)\b\s*:?\s*"
                   r"(?:available on request|n/?a|-+|see (?:leaflet|packaging))\.?", " ", s, flags=re.I)
        s = re.sub(r"\bavailable on request\b\.?", " ", s, flags=re.I)
        s = re.sub(r"\s+", " ", s).strip().rstrip(" .")
        if len(s) >= 25:                 # keep only if real content remains (not just emptied boilerplate)
            return (s + ".")[:600]
    # fallback: a contents / capacity statement
    m = (re.search(r"((?:this\s+(?:package|pack|kit)|the\s+[\w\s/-]{0,24}?kit|box\s+contents?)\s*:?\s*"
                   r"contains?\b[^.]{3,240})", txt, re.I)
         or re.search(r"\bcontents?\s*:?\s*(1\s*x\b[^.\n]{3,160})", txt, re.I)
         or re.search(r"((?:this\s+)?(?:box|unit|container)\s+(?:will\s+)?holds?\b[^.]{3,120})", txt, re.I))
    if not m:
        return ""
    s = re.split(r"\s+(?:more product info|read more|sign in for price|quickfind code)\b",
                 re.sub(r"\s+", " ", m.group(1)), flags=re.I)[0].strip()
    return s[:300]


def read_size(title, pid):
    """Volume / strength / dimensions by the owner rule (name -> labelled Size field -> page). '' when none.
    A dimension like '13x13cm' or '457x725x975mm' is a size too."""
    s = size_of(title) or _dim(title)                      # 1. NAME (volume/strength, or a dimension)
    if s:
        return s
    if pid:
        txt = page_text(pid)
        lf = labelled_fields(txt)
        for key in ("size", "strength", "volume"):         # 2. labelled field
            if lf.get(key):
                s = size_of(lf[key]) or _dim(lf[key])
                if s:
                    return s
        s = size_of(txt[:400]) or _dim(txt[:400])          # 3. page text
        if s:
            return s
    return ""
