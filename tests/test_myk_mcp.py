import datetime
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import myk_mcp  # noqa: E402

HERE = os.path.dirname(__file__)


def fixture(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


class ParseTest(unittest.TestCase):
    def test_standards(self):
        items = myk_mcp.parse_standards(fixture("standards.html"))
        self.assertEqual([i["code"] for i in items], ["99UMS0001-3", "99UMS0002-5"])
        first = items[0]
        self.assertEqual(first["level"], 3)
        self.assertEqual(first["revision"], "01")
        self.assertEqual(first["sector"], "İnşaat")
        self.assertEqual(first["official_gazette"], "07.05.2019 - 30767 (Mükerrer)")
        self.assertEqual(first["note"], "Yürürlük süresi uzatıldı.")
        self.assertTrue(first["pdf"].startswith("https://portal.myk.gov.tr/index.php?option="))
        self.assertNotIn("&amp;", first["pdf"])
        self.assertEqual(items[1]["name"], "Katı' Sanatkarı")
        self.assertIsNone(items[1]["note"])

    def test_qualifications(self):
        items = myk_mcp.parse_qualifications(fixture("qualifications.html"))
        self.assertEqual(len(items), 1)
        q = items[0]
        self.assertEqual((q["name"], q["level"], q["sector"]), ("Örnek Elemanı", 4, "Bilişim Teknolojileri"))
        first, second = q["revisions"]
        self.assertEqual(first["approved"], "26.12.2012 2012/98")
        self.assertEqual(first["status"], "Tadil Edildi")
        self.assertEqual(second["approved"], "17.07.2024 2024/140")
        self.assertEqual(second["certification_bodies"], [
            {"name": "Örnek Belgelendirme A.Ş.", "phone": "(000) 000-0000", "fee": "1.500,00 TL",
             "fee_date": "16/07/2026", "suspended": False},
            {"name": "Ücretsiz Kuruluş", "phone": None, "fee": None, "fee_date": None, "suspended": True},
        ])
        self.assertEqual(second["note"], "Süresi uzatıldı.")
        self.assertIsNone(second["status"])
        self.assertEqual(first["certification_bodies"], [])
        self.assertTrue(first["pdf"].endswith("fileName=99UY0001-4+Rev+01&option=com_yeterlilik"))

    def test_qualifications_without_body_data(self):
        page = fixture("qualifications.html").split("<script>")[0]
        revs = myk_mcp.parse_qualifications(page)[0]["revisions"]
        self.assertEqual(revs[1]["certification_bodies"], [])


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.items = myk_mcp.parse_standards(fixture("standards.html"))

    def test_turkish_letters_optional(self):
        self.assertEqual(myk_mcp.search(self.items, "ornek operator")[1], 1)
        self.assertEqual(myk_mcp.search(self.items, "ÖRNEK")[1], 1)
        self.assertEqual(myk_mcp.search(self.items, "insaat")[1], 1)

    def test_filters(self):
        self.assertEqual(myk_mcp.search(self.items, level=5)[0][0]["code"], "99UMS0002-5")
        self.assertEqual(myk_mcp.search(self.items, sector="kultur")[1], 1)
        self.assertEqual(myk_mcp.search(self.items, limit=1)[1], 2)

    def test_dotted_i(self):
        self.assertEqual(myk_mcp.fold("İSTANBUL ISPARTA"), "istanbul isparta")


class DocumentTest(unittest.TestCase):
    TEXT = "\n".join([
        "GİRİŞ", "Bu yeterlilik sınavı iki bölümden oluşur.", "", "Teorik sınav", "Soru sayısı 20",
        "", "", "İŞ SAĞLIĞI VE GÜVENLİĞİ", "Kişisel koruyucu donanım kullanır.", "Son satır",
    ])

    def test_passages_find_words_across_lines(self):
        shown, total = myk_mcp.passages(self.TEXT, "teorik sinav", context=0)
        self.assertEqual(total, 1)
        self.assertIn("Teorik sınav", shown[0])

    def test_passages_merge_and_count(self):
        shown, total = myk_mcp.passages(self.TEXT, "sınav")
        self.assertEqual(total, 1)
        self.assertTrue(shown[0].startswith("[satır 1]"))

    def test_dotted_capitals_match(self):
        self.assertEqual(myk_mcp.passages(self.TEXT, "is sagligi")[1], 1)

    def test_no_match(self):
        self.assertEqual(myk_mcp.passages(self.TEXT, "kaynak"), ([], 0))

    def test_pdf_text_is_cached(self):
        myk_mcp._pdf_cache.clear()
        with mock.patch.object(myk_mcp, "fetch", return_value=b"%PDF-1.5 x") as fetch, \
                mock.patch.object(myk_mcp, "extract", return_value="a\f\n\n\n\nb  "):
            self.assertEqual(myk_mcp.pdf_text("u"), "a\n\nb")
            myk_mcp.pdf_text("u")
        self.assertEqual(fetch.call_count, 1)

    def test_not_a_pdf(self):
        myk_mcp._pdf_cache.clear()
        with mock.patch.object(myk_mcp, "fetch", return_value=b"<html>"):
            with self.assertRaises(RuntimeError):
                myk_mcp.pdf_text("v")


class RequirementTest(unittest.TestCase):
    def pages(self, name, url, max_age=None, data=None):
        if name == "qualifications.html":
            return fixture("qualifications.html")
        if name in ("q_required_ek1.html", "q_green.html"):
            return '<tr class="" data-yet-group="99UY0001-4">'
        return ""

    def test_marks_and_filters(self):
        with mock.patch.object(myk_mcp, "cached_page", side_effect=self.pages):
            item = myk_mcp.qualifications()[0]
            self.assertIn("ek madde 1", item["certificate_required"])
            self.assertFalse(item["hazardous"])
            out = myk_mcp.tool_search_qualifications({"certificate_required": True})
            self.assertEqual(out["total"], 1)
            self.assertIn("Ustalık belgesi", out["about_required"])
            self.assertEqual(myk_mcp.tool_search_qualifications({"hazardous": True})["total"], 0)
            self.assertEqual(myk_mcp.tool_search_qualifications({"certificate_required": False})["total"], 0)
            self.assertTrue(item["green"])
            self.assertFalse(item["digital"])
            self.assertEqual(myk_mcp.tool_search_qualifications({"green": True})["total"], 1)
            self.assertEqual(myk_mcp.tool_search_qualifications({"green": True, "digital": True})["total"], 0)
            self.assertEqual(myk_mcp.tool_search_qualifications({"digital": False})["total"], 1)

    def test_post_fields_sent(self):
        seen = {}

        def pages(name, url, max_age=None, data=None):
            seen[name] = data
            return self.pages(name, url)

        with mock.patch.object(myk_mcp, "cached_page", side_effect=pages):
            myk_mcp.qualifications()
        self.assertEqual(seen["q_required_ek1.html"]["yeterlilik_belge_zorunluluk_durum"], "1")
        self.assertEqual(seen["q_hazardous.html"]["tehlikeli"], "1")
        self.assertEqual(seen["q_digital.html"]["dijital"], "0")
        self.assertEqual(seen["q_green.html"]["yesil"], "0")
        self.assertIsNone(seen["qualifications.html"])

    def test_portal_error_keeps_search_working(self):
        def pages(name, url, max_age=None, data=None):
            if data:
                raise OSError("timeout")
            return fixture("qualifications.html")

        with mock.patch.object(myk_mcp, "cached_page", side_effect=pages):
            item = myk_mcp.qualifications()[0]
        self.assertIsNone(item["certificate_required"])
        self.assertIsNone(item["hazardous"])
        self.assertIsNone(item["green"])


class RecentTest(unittest.TestCase):
    STAGE_ROW = ('<tr class="" data-yet-group="99UY0009-3"><td rowspan="1">1</td><td rowspan="1">99UY0009-3</td>'
                 '<td class="myk-uy-ad" rowspan="1">Taslak Elemanı</td>'
                 '<td rowspan="1"><span class="myk-tag myk-tag-ok">3</span></td>'
                 '<td class="myk-uy-sektor" rowspan="1">Enerji</td><td class="myk-center myk-num">99UY0009-3/01</td>'
                 '<td></td><td class="myk-uy-karar-cell"><span class="myk-uy-karar-tarih">01.01.2020</span>'
                 '<span class="myk-uy-karar-sayi">2020/1</span></td>'
                 '<td><a href="/index.php?dl=Yeterlilik%2F9%2F&amp;fileName=x&amp;option=com_yeterlilik" '
                 'title="PDF İndir">pdf</a></td></tr>')

    def pages(self, name, url, max_age=None, data=None):
        if name == "standards.html":
            return fixture("standards.html")
        if name == "qualifications.html":
            return fixture("qualifications.html")
        if name == "q_stage_5.html":
            return self.STAGE_ROW
        return ""

    def run_tool(self, day, **args):
        with mock.patch.object(myk_mcp, "cached_page", side_effect=self.pages), \
                mock.patch.object(myk_mcp, "today", return_value=day):
            return myk_mcp.tool_recent_changes(args)

    def test_window(self):
        out = self.run_tool(datetime.date(2026, 9, 1), days=30)
        self.assertEqual([s["code"] for s in out["standards"]], ["99UMS0002-5"])
        self.assertEqual(out["qualifications"], [])
        out = self.run_tool(datetime.date(2024, 8, 1), days=30)
        self.assertEqual([q["revision"] for q in out["qualifications"]], ["99UY0001-4/02"])

    def test_in_progress(self):
        out = self.run_tool(datetime.date(2026, 9, 1), kind="in_progress")
        self.assertEqual(set(out), {"since", "source", "in_progress"})
        row = out["in_progress"][0]
        self.assertEqual((row["code"], row["stage"], row["revision_under_review"]),
                         ("99UY0009-3", "Görüş Değerlendirme Aşamasında", "99UY0009-3/01"))

    def test_one_stage_failing_keeps_the_rest(self):
        def pages(name, url, max_age=None, data=None):
            if name == "q_stage_2.html":
                raise OSError("timeout")
            return self.pages(name, url, max_age, data)

        with mock.patch.object(myk_mcp, "cached_page", side_effect=pages), \
                mock.patch.object(myk_mcp, "today", return_value=datetime.date(2026, 9, 1)):
            out = myk_mcp.tool_recent_changes({})
        self.assertEqual(out["in_progress_unavailable"], ["Sektör Komitesinde"])
        self.assertEqual(len(out["in_progress"]), 1)
        self.assertEqual(len(out["standards"]), 1)

    def test_empty_window_reports_latest_dates(self):
        out = self.run_tool(datetime.date(2026, 9, 1), days=1)
        self.assertEqual(out["standards"], [])
        self.assertEqual(out["latest_standard_gazette"], "2026-08-23")
        self.assertEqual(out["latest_qualification_approval"], "2024-07-17")

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            self.run_tool(datetime.date(2026, 9, 1), kind="bogus")
        with self.assertRaises(ValueError):
            self.run_tool(datetime.date(2026, 9, 1), days=0)

    def test_folder_link_is_not_a_pdf(self):
        item = myk_mcp.parse_qualifications(self.STAGE_ROW)[0]
        self.assertIsNone(item["revisions"][0]["pdf"])

    def test_date_of(self):
        self.assertEqual(myk_mcp.date_of("07.05.2019 - 30767 (Mükerrer)"), datetime.date(2019, 5, 7))
        self.assertIsNone(myk_mcp.date_of(None))


class RelatedTest(unittest.TestCase):
    STANDARDS = [{"code": "99UMS0001-3", "name": "Örnek Operatör", "level": 3, "pdf": "s1"},
                 {"code": "99UMS0002-4", "name": "Yardımcı Örnek", "level": 4, "pdf": "s2"},
                 {"code": "99UMS0003-3", "name": "Başka Meslek", "level": 3, "pdf": "s3"}]
    QUALS = [{"code": "99UY0001-3", "name": "Örnek Operatör", "level": 3},
             {"code": "99UY0002-4", "name": "Örnek Operatör Yardımcısı", "level": 4},
             {"code": "99UY0003-3", "name": "Başka Meslek", "level": 3}]
    TEXTS = {
        "99UY0001-3": "8 AMAÇ\nÖrnek 99UMS0009-9 burada sayılmaz\n9 YETERLİLİĞE KAYNAK TEŞKİL EDEN MESLEK STANDART(LAR)I\n"
                      "Örnek Operatör (Seviye 3) Ulusal Meslek Standardı -99UMS0001-3\n"
                      "Eski Standart 98 UMS 0005 \u2013 2\n10 YETERLİLİK SINAVINA GİRİŞ ŞART(LAR)I",
        "99UY0002-4": "KAYNAK TEŞKİL EDEN\n99UMS0002-4\nSINAVINA GİRİŞ",
    }

    def run_tool(self, **args):
        with mock.patch.object(myk_mcp, "standards", return_value=self.STANDARDS), \
                mock.patch.object(myk_mcp, "qualifications", return_value=self.QUALS), \
                mock.patch.object(myk_mcp, "document", side_effect=lambda code, rev=None: ("", self.TEXTS[code])):
            return myk_mcp.tool_related(args)

    def test_cited_section(self):
        self.assertEqual(myk_mcp.cited_standards(self.TEXTS["99UY0001-3"]), (["99UMS0001-3", "98UMS0005-2"], True))
        self.assertEqual(myk_mcp.cited_standards("12UMS0200-4 ve yine 12UMS0200-4"), (["12UMS0200-4"], False))
        toc = "İÇİNDEKİLER\nKAYNAK TEŞKİL EDEN 3\nSINAVINA GİRİŞ 4\n"
        self.assertEqual(myk_mcp.cited_standards(toc + self.TEXTS["99UY0001-3"])[0], ["99UMS0001-3", "98UMS0005-2"])

    def test_from_qualification(self):
        out = self.run_tool(code="99uy0001-3")
        self.assertEqual(out["standards"][0], {"code": "99UMS0001-3", "name": "Örnek Operatör", "level": 3, "pdf": "s1"})
        self.assertIsNone(out["standards"][1]["name"])

    def test_from_standard(self):
        out = self.run_tool(code="99UMS0001-3")
        self.assertEqual([q["code"] for q in out["qualifications"]], ["99UY0001-3"])
        self.assertEqual(out["checked"], 2)
        self.assertEqual(self.run_tool(code="99UMS0001-3", limit=1)["more_candidates"], 1)
        self.assertEqual(self.run_tool(code="99UMS0001-3", limit=-3)["checked"], 1)
        out = self.run_tool(code="99UMS0003-3")
        self.assertEqual((out["qualifications"], out["unchecked"]), ([], ["99UY0003-3"]))
        self.assertIn("note", out)


class ProtocolTest(unittest.TestCase):
    def run_server(self, *messages):
        out = io.StringIO()
        myk_mcp.serve(io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n"), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_handshake_and_list(self):
        replies = self.run_server(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2024-11-05")
        names = [t["name"] for t in replies[1]["result"]["tools"]]
        self.assertEqual(names, ["search_standards", "search_qualifications", "recent_changes", "related",
                                 "read_standard", "search_document", "read_qualification"])

    def test_tool_call_uses_cached_list(self):
        with mock.patch.object(myk_mcp, "cached_page", return_value=fixture("standards.html")):
            reply = self.run_server({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "search_standards", "arguments": {"query": "katı"}}})[0]
        data = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(data["total"], 1)
        self.assertIn("resmi değildir", data["source"])

    def test_errors(self):
        with mock.patch.object(myk_mcp, "cached_page", return_value=fixture("standards.html")):
            replies = self.run_server(
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                 "params": {"name": "read_standard", "arguments": {"code": "00UMS0000-0"}}},
                {"jsonrpc": "2.0", "id": 5, "method": "resources/list"},
            )
        self.assertTrue(replies[0]["result"]["isError"])
        self.assertEqual(replies[1]["error"]["code"], -32601)

    def test_long_text_is_paged(self):
        text = myk_mcp.page_of("a" * 50, 0, 20)
        self.assertTrue(text.startswith("a" * 20))
        self.assertIn("offset=20", text)


if __name__ == "__main__":
    unittest.main()
