"""MCP server for searching and reading MYK national occupational standards and qualifications.

Unofficial. Data is fetched from portal.myk.gov.tr when asked for and is not stored in this repo.
"""

import html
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

__version__ = "0.1.0"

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


def fetch(url, timeout=60):
    global _last_request
    wait = MIN_GAP - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    finally:
        _last_request = time.time()


def cached_page(name, url, max_age=LIST_MAX_AGE):
    path = os.path.join(CACHE_DIR, name)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding="utf-8") as f:
            return f.read()
    text = fetch(url).decode("utf-8", "replace")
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


def parse_qualifications(page):
    by_code = {}
    pieces = re.split(r'(?=<tr[^>]*data-yetAdiSearchId=")', page)
    for piece in pieces:
        code = re.match(r'<tr[^>]*data-yetAdiSearchId="([^"]+)"', piece)
        if not code:
            continue
        code = code.group(1)
        item = by_code.get(code)
        if item is None:
            head = re.search(r'data-yeterlilikAdiSearch="[^"]*"\s*rowspan="\d+">([^<]*)</td>\s*'
                             r'<td[^>]*>(\d+)</td>\s*<td[^>]*>([^<]*)</td>', piece)
            if not head:
                continue
            item = by_code[code] = {
                "code": code,
                "name": clean(head.group(1)),
                "level": int(head.group(2)),
                "sector": clean(head.group(3)),
                "revisions": [],
            }
        rev = re.search(r"<td>(%s/\d+)</td>" % re.escape(code), piece)
        if not rev:
            continue
        approved = re.search(r"(\d{2}\.\d{2}\.\d{4})<br>([^<]*)</td>", piece)
        note = re.search(r'tooltip2 pointer" icerik="([^"]*)"', piece)
        pdf = re.search(r'href="(/index\.php\?dl=Yeterlilik[^"]*)"', piece)
        bodies = re.findall(r"kurId=\d+' target='_blank'>([^<]+)</a>", piece)
        status = re.search(r"</i>\s*([^<]+?)\s*</span>", piece)
        item["revisions"].append({
            "revision": rev.group(1),
            "approved": " ".join(approved.groups()).strip() if approved else None,
            "status": clean(status.group(1)) if status else None,
            "note": clean(note.group(1)) if note else None,
            "certification_bodies": [clean(b) for b in bodies],
            "pdf": absolute(pdf.group(1)) if pdf else None,
        })
    return list(by_code.values())


_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(text):
    return (text or "").translate(_TR_LOWER).lower().translate(_ASCII)


def search(items, query="", level=None, sector=None, limit=20):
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
        hits.append(item)
    return hits[:limit], len(hits)


def pdf_text(url):
    tool = shutil.which("pdftotext") or next(
        (p for p in ("/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext") if os.path.exists(p)), None)
    if not tool:
        raise RuntimeError("pdftotext bulunamadı (poppler). PDF'i şuradan açabilirsiniz: " + url)
    data = fetch(url, timeout=120)
    if not data.startswith(b"%PDF"):
        raise RuntimeError("Beklenen PDF gelmedi: " + url)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "doc.pdf")
        with open(path, "wb") as f:
            f.write(data)
        out = subprocess.run([tool, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
    text = out.stdout.decode("utf-8", "replace")
    return re.sub(r"\n{3,}", "\n\n", text.replace("\f", "\n")).strip()


def standards():
    return parse_standards(cached_page("standards.html", STANDARDS_URL))


def qualifications():
    return parse_qualifications(cached_page("qualifications.html", QUALIFICATIONS_URL))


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
    hits, total = search(qualifications(), args.get("query", ""), args.get("level"), args.get("sector"),
                         int(args.get("limit", 20)))
    return {"total": total, "results": hits, "source": SOURCE_NOTE}


def tool_read_standard(args):
    item = find(standards(), args["code"])
    if not item["pdf"]:
        raise LookupError("Bu standardın PDF bağlantısı yok.")
    text = pdf_text(item["pdf"])
    head = "%s %s (Seviye %s, Rev. %s)\nResmi Gazete: %s\nPDF: %s\n%s\n\n" % (
        item["code"], item["name"], item["level"], item["revision"], item["official_gazette"] or "-",
        item["pdf"], SOURCE_NOTE)
    return head + page_of(text, int(args.get("offset", 0)), int(args.get("max_chars", 20000)))


def tool_read_qualification(args):
    item = find(qualifications(), args["code"])
    revs = [r for r in item["revisions"] if r["pdf"]]
    if args.get("revision"):
        revs = [r for r in revs if r["revision"].endswith("/" + str(args["revision"]).zfill(2))]
    if not revs:
        raise LookupError("Bu yeterlilik için PDF bulunamadı.")
    rev = revs[-1]
    text = pdf_text(rev["pdf"])
    head = "%s %s (Seviye %s), revizyon %s\nOnay: %s\nPDF: %s\n%s\n\n" % (
        item["code"], item["name"], item["level"], rev["revision"], rev["approved"] or "-", rev["pdf"],
        SOURCE_NOTE)
    return head + page_of(text, int(args.get("offset", 0)), int(args.get("max_chars", 20000)))


_FILTERS = {
    "query": {"type": "string", "description": "Ad, kod ya da sektörde geçen kelimeler. Türkçe karakter şart değil."},
    "level": {"type": "integer", "description": "Seviye (2-8)"},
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
        "description": "MYK ulusal yeterliliklerinde arar. Revizyonları, onay tarihlerini, yetkili belgelendirme kuruluşlarını ve PDF linklerini döner.",
        "inputSchema": {"type": "object", "properties": _FILTERS},
    }),
    "read_standard": (tool_read_standard, {
        "description": "Bir ulusal meslek standardının PDF metnini getirir (örnek kod: 13UMS0383-3). Uzun metinler parça parça gelir.",
        "inputSchema": {"type": "object", "required": ["code"],
                        "properties": {"code": {"type": "string"}, **_PAGING}},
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


def main():
    serve()


if __name__ == "__main__":
    main()
