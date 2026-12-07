"""MCP server for searching and reading MYK national occupational standards and qualifications.

Unofficial. Data is fetched from portal.myk.gov.tr when asked for and is not stored in this repo.
"""

import collections
import datetime
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

__version__ = "0.6.0"

PORTAL = "https://portal.myk.gov.tr"
STANDARDS_URL = PORTAL + "/index.php?option=com_meslek_std_taslak&view=taslak_listesi_yeni&msd=2"
QUALIFICATIONS_URL = PORTAL + "/index.php?option=com_yeterlilik&view=arama"
USER_AGENT = "myk-mcp/" + __version__
CACHE_DIR = os.environ.get("MYK_MCP_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "myk-mcp")
LIST_MAX_AGE = 24 * 3600
MIN_GAP = 1.0
SOURCE_NOTE = ("Kaynak: Mesleki Yeterlilik Kurumu (portal.myk.gov.tr). Bu sunucu resmi değildir; "
               "bağlayıcı metin için resmi PDF'e bakın.")

_last_request = 0.0


def fetch(url, timeout=60, data=None):
    global _last_request
    wait = MIN_GAP - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    finally:
        _last_request = time.time()


def cached_page(name, url, max_age=None, data=None):
    max_age = LIST_MAX_AGE if max_age is None else max_age
    path = os.path.join(CACHE_DIR, name)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding="utf-8") as f:
            return f.read()
    text = fetch(url, data=data).decode("utf-8", "replace")
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return text


def clean(text):
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


def absolute(href):
    return urllib.parse.urljoin(PORTAL + "/", html.unescape(href))


def strip_tags(text):
    return clean(re.sub(r"<[^>]+>", " ", text))


def parse_standards(page):
    items = []
    for row in re.findall(r'<tr class="(?:odd|even)_row".*?</tr>', page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 9 or "UMS" not in cells[1]:
            continue
        level = re.search(r"\d+", cells[3])
        note = re.search(r'icerik="([^"]*)"', cells[7])
        pdf = re.search(r'href="([^"]*)"', cells[8])
        items.append({
            "code": strip_tags(cells[1]),
            "name": strip_tags(cells[2]),
            "level": int(level.group(0)) if level else None,
            "revision": strip_tags(cells[4]) or None,
            "sector": strip_tags(cells[5]) or None,
            "prepared_by": strip_tags(cells[6]) or None,
            "official_gazette": strip_tags(cells[7]) or None,
            "note": clean(note.group(1)) if note else None,
            "pdf": absolute(pdf.group(1)) if pdf else None,
        })
    return items


def certification_bodies(page):
    at = page.find("window.MYK_UY_YBK")
    if at < 0:
        return {}
    try:
        data, _ = json.JSONDecoder().raw_decode(page, page.index("{", at))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def body(row):
    _, name, suspended, phone, fee, tariff_date = (list(row) + [""] * 6)[:6]
    fee = clean(str(fee))
    return {
        "name": clean(name),
        "phone": clean(phone) or None,
        "fee": fee + " TL" if re.search(r"\d", fee) else None,
        "fee_date": clean(tariff_date) or None,
        "suspended": str(suspended) == "1",
    }


def parse_qualifications(page):
    bodies = certification_bodies(page)
    by_code = {}
    for piece in re.split(r"(?=<tr\b[^>]*data-yet-group=)", page)[1:]:
        code = re.match(r'<tr\b[^>]*data-yet-group="([^"]+)"', piece).group(1)
        item = by_code.get(code)
        if item is None:
            name = re.search(r'<td class="myk-uy-ad"[^>]*>(.*?)</td>', piece, re.S)
            if not name:
                continue
            level = re.search(r"myk-tag[^\"]*\">\s*(\d+)", piece)
            sector = re.search(r'<td class="myk-uy-sektor"[^>]*>(.*?)</td>', piece, re.S)
            item = by_code[code] = {
                "code": code,
                "name": strip_tags(name.group(1)),
                "level": int(level.group(1)) if level else None,
                "sector": strip_tags(sector.group(1)) if sector else None,
                "revisions": [],
            }
        rev = re.search(r">(%s/\d+)</td>" % re.escape(code), piece)
        if not rev:
            continue
        day = re.search(r'myk-uy-karar-tarih">([^<]*)<', piece)
        number = re.search(r'myk-uy-karar-sayi">([^<]*)<', piece)
        cell = re.search(r'myk-uy-karar-cell">(.*?)</td>', piece, re.S)
        note = re.search(r'data-icerik="([^"]*)"', cell.group(1)) if cell else None
        status = re.search(r'data-modal-title="Tadil[^"]*".*?</i>\s*([^<]+?)\s*</button>', piece, re.S)
        key = re.search(r'data-ybk-key="([^"]+)"', piece)
        pdf = re.search(r'<a href="(/index\.php\?dl=Yeterlilik[^"]*)"[^>]*title="PDF', piece)
        item["revisions"].append({
            "revision": rev.group(1),
            "approved": " ".join(clean(m.group(1)) for m in (day, number) if m) or None,
            "status": clean(status.group(1)) if status else None,
            "note": clean(note.group(1)) if note else None,
            "certification_bodies": [body(b) for b in bodies.get(html.unescape(key.group(1)), [])] if key else [],
            "pdf": absolute(pdf.group(1)) if pdf and not pdf.group(1).split("&")[0].endswith("%2F") else None,
        })
    return list(by_code.values())


_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(text):
    return (text or "").translate(_TR_LOWER).lower().translate(_ASCII)


def search(items, query="", level=None, sector=None, limit=20, keep=None):
    words = fold(query).split()
    hits = []
    for item in items:
        hay = fold(" ".join(str(item.get(k) or "") for k in ("code", "name", "sector")))
        if not all(w in hay for w in words):
            continue
        if level is not None and item.get("level") != int(level):
            continue
        if sector and fold(sector) not in fold(item.get("sector")):
            continue
        if keep and not keep(item):
            continue
        hits.append(item)
    return hits[:limit], len(hits)


_pdf_cache = collections.OrderedDict()


def pdftotext_path():
    found = shutil.which("pdftotext")
    if found:
        return found
    for path in ("/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext"):
        if os.path.exists(path):
            return path
    return None


def extract(data):
    tool = pdftotext_path()
    if tool:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "doc.pdf")
            with open(path, "wb") as f:
                f.write(data)
            out = subprocess.run([tool, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
        return out.stdout.decode("utf-8", "replace")
    try:
        import pypdf
    except ImportError:
        return None
    reader = pypdf.PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def pdf_text(url):
    if url in _pdf_cache:
        _pdf_cache.move_to_end(url)
        return _pdf_cache[url]
    data = fetch(url, timeout=120)
    if not data.startswith(b"%PDF"):
        raise RuntimeError("Beklenen PDF gelmedi: " + url)
    text = extract(data)
    if text is None:
        raise RuntimeError("PDF okunamadı: pypdf ya da pdftotext gerekiyor. PDF: " + url)
    text = "\n".join(line.rstrip() for line in text.replace("\f", "\n").splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    _pdf_cache[url] = text
    if len(_pdf_cache) > 8:
        _pdf_cache.popitem(last=False)
    return text


def standards():
    return parse_standards(cached_page("standards.html", STANDARDS_URL))


_FORM_DEFAULTS = {"tehlikeli": "2", "meslekiyeterlik": "2", "dijital": "2", "yesil": "2"}
_LABELS = {
    "ek1": "Zorunlu: 5544 sayılı Kanun ek madde 1 (tehlikeli ve çok tehlikeli işler)",
    "other": "Zorunlu: diğer mevzuat",
}
REQUIRED_NOTE = (
    "5544 sayılı Kanun ek madde 1: Bakanlık tebliğinde sayılan tehlikeli ve çok tehlikeli mesleklerde "
    "MYK belgesi olmayan kişi çalıştırılamaz. Ustalık belgesi olanlar ve ilgili alanda mesleki ve teknik "
    "eğitim diploması olanlar muaftır. Metin: https://www.mevzuat.gov.tr/MevzuatMetin/1.5.5544.pdf")


def filtered_codes(name, fields):
    data = dict(_FORM_DEFAULTS, **fields)
    page = cached_page(name, QUALIFICATIONS_URL, data=data)
    return set(re.findall(r'<tr\b[^>]*data-yet-group="([^"]+)"', page))


def mark_requirements(items):
    try:
        ek1 = filtered_codes("q_required_ek1.html", {"yeterlilik_belge_zorunluluk_durum": "1"})
        other = filtered_codes("q_required_other.html", {"yeterlilik_belge_zorunluluk_durum_diger": "1"})
        hazardous = filtered_codes("q_hazardous.html", {"tehlikeli": "1"})
        digital = filtered_codes("q_digital.html", {"dijital": "0"})
        green = filtered_codes("q_green.html", {"yesil": "0"})
    except OSError:
        for item in items:
            item["certificate_required"] = item["hazardous"] = item["digital"] = item["green"] = None
        return items
    for item in items:
        code = item["code"]
        item["certificate_required"] = _LABELS["ek1"] if code in ek1 else _LABELS["other"] if code in other else None
        item["hazardous"] = code in hazardous
        item["digital"] = code in digital
        item["green"] = code in green
    return items


STAGES = {"2": "Sektör Komitesinde", "4": "Görüş Aşamasında", "5": "Görüş Değerlendirme Aşamasında",
          "7": "Yönetim Kurulu Aşamasında"}


def today():
    return datetime.date.today()


def date_of(text):
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text or "")
    return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def in_progress():
    out, missing = [], []
    for value, stage in STAGES.items():
        try:
            page = cached_page("q_stage_%s.html" % value, QUALIFICATIONS_URL,
                               data=dict(_FORM_DEFAULTS, durum_id=value))
        except OSError:
            missing.append(stage)
            continue
        for item in parse_qualifications(page):
            rev = item["revisions"][-1] if item["revisions"] else {}
            out.append({"code": item["code"], "name": item["name"], "level": item["level"], "sector": item["sector"],
                        "revision_under_review": rev.get("revision"), "stage": stage})
    return out, missing


def qualifications():
    return mark_requirements(parse_qualifications(cached_page("qualifications.html", QUALIFICATIONS_URL)))


def find(items, code):
    want = code.strip().upper()
    for item in items:
        if item["code"].upper() == want:
            return item
    raise LookupError("Bu kodla kayıt yok: " + code)


def page_of(text, offset, max_chars):
    part = text[offset:offset + max_chars]
    rest = len(text) - offset - len(part)
    if rest > 0:
        part += "\n\n[Devamı var: %d karakter daha. offset=%d ile devam edin.]" % (rest, offset + len(part))
    return part


def tool_search_standards(args):
    hits, total = search(standards(), args.get("query", ""), args.get("level"), args.get("sector"),
                         int(args.get("limit", 20)))
    return {"total": total, "results": hits, "source": SOURCE_NOTE}


def tool_search_qualifications(args):
    want_required = args.get("certificate_required")
    flags = {k: bool(args[k]) for k in ("hazardous", "digital", "green") if args.get(k) is not None}

    def keep(item):
        if want_required is not None and bool(item.get("certificate_required")) != bool(want_required):
            return False
        return all(item.get(k) == v for k, v in flags.items())

    hits, total = search(qualifications(), args.get("query", ""), args.get("level"), args.get("sector"),
                         int(args.get("limit", 20)), keep)
    out = {"total": total, "results": hits, "source": SOURCE_NOTE}
    if any(h.get("certificate_required") for h in hits) or want_required:
        out["about_required"] = REQUIRED_NOTE
    return out


def tool_recent_changes(args):
    days = int(args.get("days", 90))
    kind = args.get("kind", "all")
    if kind not in ("all", "standards", "qualifications", "in_progress"):
        raise ValueError("kind şunlardan biri olmalı: all, standards, qualifications, in_progress")
    if days < 1:
        raise ValueError("days en az 1 olmalı")
    since = today() - datetime.timedelta(days=days)
    out = {"since": since.isoformat(), "source": SOURCE_NOTE}
    if kind in ("all", "standards"):
        rows, newest = [], None
        for item in standards():
            day = date_of(item["official_gazette"])
            if day:
                newest = max(newest or day, day)
            if day and day >= since:
                rows.append((day, item))
        out["standards"] = [i for _, i in sorted(rows, key=lambda r: r[0], reverse=True)]
        out["latest_standard_gazette"] = newest.isoformat() if newest else None
    if kind in ("all", "qualifications"):
        rows, newest = [], None
        for item in parse_qualifications(cached_page("qualifications.html", QUALIFICATIONS_URL)):
            dated = [(date_of(r["approved"]), r) for r in item["revisions"] if date_of(r["approved"])]
            if not dated:
                continue
            day, rev = max(dated, key=lambda d: (d[0], d[1]["revision"]))
            newest = max(newest or day, day)
            if day >= since:
                rows.append((day, {"code": item["code"], "name": item["name"], "level": item["level"],
                                   "sector": item["sector"], "revision": rev["revision"],
                                   "approved": rev["approved"], "pdf": rev["pdf"]}))
        out["qualifications"] = [i for _, i in sorted(rows, key=lambda r: r[0], reverse=True)]
        out["latest_qualification_approval"] = newest.isoformat() if newest else None
    if kind in ("all", "in_progress"):
        out["in_progress"], missing = in_progress()
        if missing:
            out["in_progress_unavailable"] = missing
    return out


def document(code, revision=None):
    if "UMS" in code.upper():
        item = find(standards(), code)
        if not item["pdf"]:
            raise LookupError("Bu standardın PDF bağlantısı yok.")
        head = "%s %s (Seviye %s, Rev. %s)\nResmi Gazete: %s\nPDF: %s\n%s" % (
            item["code"], item["name"], item["level"], item["revision"], item["official_gazette"] or "-",
            item["pdf"], SOURCE_NOTE)
        return head, pdf_text(item["pdf"])
    item = find(qualifications(), code)
    revs = [r for r in item["revisions"] if r["pdf"]]
    if revision:
        revs = [r for r in revs if r["revision"].endswith("/" + str(revision).zfill(2))]
    if not revs:
        raise LookupError("Bu yeterlilik için PDF bulunamadı.")
    rev = revs[-1]
    head = "%s %s (Seviye %s), revizyon %s\nOnay: %s\nPDF: %s\n%s" % (
        item["code"], item["name"], item["level"], rev["revision"], rev["approved"] or "-", rev["pdf"],
        SOURCE_NOTE)
    return head, pdf_text(rev["pdf"])


def tool_read_standard(args):
    head, text = document(args["code"])
    return head + "\n\n" + page_of(text, int(args.get("offset", 0)), int(args.get("max_chars", 20000)))


def tool_read_qualification(args):
    head, text = document(args["code"], args.get("revision"))
    return head + "\n\n" + page_of(text, int(args.get("offset", 0)), int(args.get("max_chars", 20000)))


def passages(text, query, max_hits=10, context=3):
    words = fold(query).split()
    if not words:
        raise ValueError("Aranacak kelime boş.")
    lines = text.splitlines()
    folded = [fold(line) for line in lines]
    spans = []
    for i in range(len(lines)):
        window = " ".join(folded[i:i + 3])
        if all(w in window for w in words) and any(w in folded[i] for w in words):
            lo, hi = max(0, i - context), min(len(lines), i + 3 + context)
            if spans and lo <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], hi)
            else:
                spans.append([lo, hi])
    shown = ["[satır %d]\n%s" % (lo + 1, "\n".join(lines[lo:hi]).strip()) for lo, hi in spans[:max_hits]]
    return shown, len(spans)


def tool_search_document(args):
    head, text = document(args["code"], args.get("revision"))
    shown, total = passages(text, args["query"], int(args.get("max_hits", 10)))
    if not shown:
        return head + "\n\nBelgede '%s' geçmiyor." % args["query"]
    more = "" if total <= len(shown) else "\n\n[%d yerden %d tanesi gösterildi.]" % (total, len(shown))
    return head + "\n\n" + "\n\n---\n\n".join(shown) + more


UMS_CODE = re.compile(r"(\d{2})\s*UMS\s*(\d{4})\s*[-\u2013]\s*(\d)")


def ums_codes(text):
    return list(dict.fromkeys("%sUMS%s-%s" % m.groups() for m in UMS_CODE.finditer(text)))


def cited_standards(text):
    for m in re.finditer("KAYNAK TEŞKİL EDEN", text):
        end = text.find("SINAVINA GİRİŞ", m.end())
        found = ums_codes(text[m.end():end]) if end > 0 else []
        if found:
            return found, True
    return ums_codes(text), False


def tool_related(args):
    code = args["code"].strip().upper()
    if "UMS" in code:
        std = find(standards(), code)
        words = re.findall(r"\w+", fold(std["name"]))
        candidates = [q for q in qualifications() if all(w in fold(q["name"]) for w in words)]
        candidates.sort(key=lambda q: (fold(q["name"]) != fold(std["name"]), q["level"] != std["level"]))
        limit = max(1, int(args.get("limit", 6)))
        found, unchecked = [], []
        for q in candidates[:limit]:
            try:
                cites = cited_standards(document(q["code"])[1])[0]
            except (OSError, LookupError, RuntimeError):
                unchecked.append(q["code"])
                continue
            if std["code"] in cites:
                found.append({"code": q["code"], "name": q["name"], "level": q["level"]})
        out = {"standard": {"code": std["code"], "name": std["name"], "level": std["level"]},
               "qualifications": found, "checked": min(len(candidates), limit), "source": SOURCE_NOTE}
        if unchecked:
            out["unchecked"] = unchecked
        if len(candidates) > limit:
            out["more_candidates"] = len(candidates) - limit
        if not found:
            out["note"] = ("Kontrol edilen yeterliliklerde bu standart kaynak gösterilmiyor. Adı farklı bir yeterlilik "
                           "bu standarda dayanıyor olabilir.")
        return out
    item = find(qualifications(), code)
    by_code = {s["code"]: s for s in standards()}
    rows = []
    cites, in_section = cited_standards(document(code, args.get("revision"))[1])
    for c in cites:
        s = by_code.get(c)
        rows.append({"code": c, "name": s["name"], "level": s["level"], "pdf": s["pdf"]} if s
                    else {"code": c, "name": None, "note": "Güncel standart listesinde yok"})
    out = {"qualification": {"code": item["code"], "name": item["name"], "level": item["level"]},
           "standards": rows, "source": SOURCE_NOTE}
    if not in_section:
        out["note"] = "PDF'te kaynak standart bölümü bulunamadı; kodlar metnin tamamından toplandı."
    return out


_FILTERS = {
    "query": {"type": "string", "description": "Ad, kod ya da sektörde geçen kelimeler. Türkçe karakter şart değil."},
    "level": {"type": "integer", "description": "Seviye, örneğin 4"},
    "sector": {"type": "string", "description": "Sektör adı ya da bir kısmı"},
    "limit": {"type": "integer", "description": "En fazla kaç sonuç (varsayılan 20)"},
}
_PAGING = {
    "offset": {"type": "integer", "description": "Metnin kaçıncı karakterinden başlansın (varsayılan 0)"},
    "max_chars": {"type": "integer", "description": "En fazla kaç karakter (varsayılan 20000)"},
}

TOOLS = {
    "search_standards": (tool_search_standards, {
        "description": "MYK ulusal meslek standartlarında arar. Kod, ad, seviye, sektör, Resmi Gazete tarihi ve PDF linki döner.",
        "inputSchema": {"type": "object", "properties": _FILTERS},
    }),
    "search_qualifications": (tool_search_qualifications, {
        "description": "MYK ulusal yeterliliklerinde arar. Belgenin zorunlu olup olmadığını, tehlikeli iş sayılıp "
                       "sayılmadığını, MYK'nın dijital ya da yeşil beceri saydığı meslekleri, revizyonları, onay "
                       "tarihlerini, yetkili belgelendirme kuruluşlarını (telefon ve belge ücretiyle) ve PDF "
                       "linklerini döner.",
        "inputSchema": {"type": "object", "properties": dict(_FILTERS, **{
            "certificate_required": {"type": "boolean",
                                     "description": "true: yalnız MYK belgesi zorunlu olanlar; false: zorunlu olmayanlar"},
            "hazardous": {"type": "boolean", "description": "true: yalnız tehlikeli iş sayılanlar"},
            "digital": {"type": "boolean", "description": "true: yalnız MYK'nın dijital beceri olarak işaretledikleri"},
            "green": {"type": "boolean", "description": "true: yalnız MYK'nın yeşil beceri olarak işaretledikleri"},
        })},
    }),
    "recent_changes": (tool_recent_changes, {
        "description": "Son 90 günde (ya da days ile verilen sürede) Resmi Gazete'de yayımlanan meslek standartlarını, "
                       "onaylanan ya da revize edilen yeterlilikleri ve şu an revizyonu süren yeterlilikleri (hangi onay "
                       "aşamasında olduklarıyla) döner. Liste boşsa en son yayım ve onay tarihleri de verilir.",
        "inputSchema": {"type": "object", "properties": {
            "days": {"type": "integer", "description": "Kaç gün geriye bakılsın (varsayılan 90)"},
            "kind": {"type": "string", "enum": ["all", "standards", "qualifications", "in_progress"],
                     "description": "Yalnız birini istemek için (varsayılan all)"},
        }},
    }),
    "related": (tool_related, {
        "description": "Standart ile yeterlilik arasında geçiş. Yeterlilik kodu verilirse PDF'inde kaynak gösterilen "
                       "meslek standartlarını, standart kodu verilirse o standardı kaynak gösteren yeterlilikleri döner. "
                       "Standarttan yeterliliğe giderken adı benzeyen yeterliliklerin PDF'leri tek tek kontrol edilir.",
        "inputSchema": {"type": "object", "required": ["code"],
                        "properties": {"code": {"type": "string", "description": "Örn. 12UY0046-4 ya da 12UMS0200-4"},
                                       "revision": {"type": "integer", "description": "Yalnız yeterliliklerde"},
                                       "limit": {"type": "integer",
                                                 "description": "Standarttan giderken en fazla kaç yeterlilik PDF'i "
                                                                "kontrol edilsin (varsayılan 6)"}}},
    }),
    "read_standard": (tool_read_standard, {
        "description": "Bir ulusal meslek standardının PDF metnini getirir (örnek kod: 13UMS0343-5). Uzun metinler parça parça gelir.",
        "inputSchema": {"type": "object", "required": ["code"],
                        "properties": {"code": {"type": "string"}, **_PAGING}},
    }),
    "search_document": (tool_search_document, {
        "description": "Bir standardın ya da yeterliliğin PDF'inde kelime arar ve geçtiği yerleri çevresiyle döndürür. "
                       "Tüm metni okumadan belirli bir konuyu (sınav, iş sağlığı, bilgi ve beceri) bulmak için.",
        "inputSchema": {"type": "object", "required": ["code", "query"],
                        "properties": {"code": {"type": "string", "description": "Standart ya da yeterlilik kodu"},
                                       "query": {"type": "string"},
                                       "revision": {"type": "integer", "description": "Yalnız yeterliliklerde"},
                                       "max_hits": {"type": "integer", "description": "En fazla kaç yer (varsayılan 10)"}}},
    }),
    "read_qualification": (tool_read_qualification, {
        "description": "Bir ulusal yeterliliğin PDF metnini getirir (örnek kod: 12UY0046-4). Revizyon verilmezse en sonuncusu.",
        "inputSchema": {"type": "object", "required": ["code"],
                        "properties": {"code": {"type": "string"},
                                       "revision": {"type": "integer", "description": "Revizyon numarası, örn. 2"},
                                       **_PAGING}},
    }),
}

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


def handle(msg):
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "myk", "version": __version__},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [dict(name=name, **spec) for name, (_, spec) in TOOLS.items()]}
    if method == "tools/call":
        name = params.get("name")
        if name not in TOOLS:
            raise KeyError("unknown tool: %s" % name)
        try:
            out = TOOLS[name][0](params.get("arguments") or {})
        except Exception as exc:
            return {"content": [{"type": "text", "text": "Hata: %s" % exc}], "isError": True}
        if not isinstance(out, str):
            out = json.dumps(out, ensure_ascii=False, indent=1)
        return {"content": [{"type": "text", "text": out}]}
    raise NotImplementedError(method)


def serve(stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            if "id" not in msg:
                continue
            try:
                reply = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
            except NotImplementedError:
                reply = {"jsonrpc": "2.0", "id": msg["id"],
                         "error": {"code": -32601, "message": "method not found"}}
            except Exception as exc:
                reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32602, "message": str(exc)}}
        stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        stdout.flush()


def check():
    global LIST_MAX_AGE
    LIST_MAX_AGE = 0
    counts = {"standards": len(standards()), "qualifications": len(qualifications())}
    print(json.dumps(counts))
    return 0 if counts["standards"] > 500 and counts["qualifications"] > 300 else 1


def main():
    if sys.argv[1:] == ["--check"]:
        sys.exit(check())
    serve()


if __name__ == "__main__":
    main()
