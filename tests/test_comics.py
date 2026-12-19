import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import create_app
from tcg_tracker.core import build_card_line, card_identity, parse_collection_line
from tcg_tracker.grading import grade_options, make_slab
from tcg_tracker.importer import parse_collection_csv
from tcg_tracker.pricing import (
    comic_graded_price,
    comic_id,
    comic_page_to_card,
    fetch_entry,
    refresh_collection,
    search_cards,
)
from tcg_tracker.storage import TrackerStore

COMIC_ID = "sample-hero/sample-hero-12-1990"
COMIC_URL = f"https://www.pricecharting.com/game/comic-books-{COMIC_ID}"
COMIC_LINE = f"Sample Hero #12 (1990) # {COMIC_ID}"


def comic_page(series_slug="sample-hero", rows=None):
    """The parts of a PriceCharting comic page the tracker reads, in the site's layout."""
    rows = rows or [
        ("Ungraded", "$40.00"),
        ("2.0", "$8.00"),
        ("8.0", "$60.00"),
        ("9.0", "$90.00"),
        ("9.6", "$-"),
        ("9.8", "$1,250.50"),
        ("10", "$4,000.00"),
    ]
    cells = "".join(
        f'<tr>\n<td>{label}</td>\n<td class="price js-price">{price}</td>\n</tr>' for label, price in rows
    )
    return f"""
    <h1 id="product_name" class="chart_title" title="1">
        Sample Hero #12 (1990)
        <a href="/console/comic-books-{series_slug}">
            Sample Hero &amp; Friends
        </a>
    </h1>
    <div class="cover">
        <a href="#"><img src='https://storage.googleapis.com/images.pricecharting.com/abc/240.jpg'
             alt="Sample Hero" class="js-show-dialog" /></a>
    </div>
    <div id="full-prices"><h2>Full Price Guide: Sample Hero #12 (1990)</h2><table>{cells}</table></div>
    <table><tr><td>1.0</td><td>$999.00</td></tr></table>
    """


class ComicGradeTests(unittest.TestCase):
    def test_comic_grades_use_the_comic_scale_and_label_types(self):
        self.assertEqual(make_slab("cgc", "9", game="CMC").grade, "9.0")
        self.assertEqual(make_slab("CBCS", "10", game="CMC").grade, "10.0")
        slab = make_slab("CGC", "9.8 ss", game="CMC")
        self.assertEqual((slab.grade, slab.label, slab.label_type), ("9.8 SIGNATURE", "NM/M SIGNATURE", "SIGNATURE"))
        self.assertEqual(make_slab("PGX", "9.8 universal", game="CMC").grade, "9.8")
        self.assertEqual(make_slab("GRADED", "0.5", game="CMC").label, "PR")

    def test_comic_and_card_scales_stay_apart(self):
        for args in (
            ("PSA", "9.8"),
            ("CGC", "9.7"),
            ("CGC", "9.8 PRISTINE"),
            ("CGC", "11"),
            ("CGC", ""),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_slab(*args, game="CMC")
        with self.assertRaises(ValueError):
            make_slab("CGC", "9.8")
        self.assertEqual(make_slab("CGC", "10 pristine").label, "PRISTINE")

    def test_comic_line_round_trips(self):
        line = f"{COMIC_LINE} {{CGC 9.8 SIGNATURE #4455667788 = 500.00}} | 100.00"
        entry = parse_collection_line(line, "CMC")
        self.assertEqual(entry.name, COMIC_LINE)
        self.assertEqual(entry.slab, make_slab("CGC", "9.8 SIGNATURE", "4455667788", 500, "CMC"))
        self.assertEqual(entry.buy_price, 100.0)
        self.assertEqual(build_card_line(entry.name, 1, "regular", "100.00", "", entry.slab), line)

    def test_grade_options_offer_both_scales(self):
        options = grade_options()
        comics = dict(options["comics"])
        self.assertEqual(list(comics), ["CGC", "CBCS", "PGX", "GRADED"])
        self.assertEqual(comics["CGC"][0], ["10.0", "GEM MINT"])
        self.assertIn(["SIGNATURE", "Signature"], options["label_types"])
        self.assertEqual(dict(options["cards"])["PSA"][0], ["10", "GEM MT"])


class ComicPageTests(unittest.TestCase):
    def test_links_become_comic_ids(self):
        for text in (
            COMIC_URL,
            f"{COMIC_URL}?q=x#full-prices",
            f"pricecharting.com/game/comic-books-{COMIC_ID}",
            f"https://www.pricecharting.com/de/game/comic-books-{COMIC_ID}",
        ):
            with self.subTest(text=text):
                self.assertEqual(comic_id(text), COMIC_ID)
        self.assertEqual(comic_id("https://www.pricecharting.com/game/pokemon-base-set/pikachu-58"), "")
        self.assertEqual(comic_id("Sample Hero 12"), "")

    def test_page_gives_title_series_cover_and_grade_prices(self):
        card = comic_page_to_card(comic_page(), COMIC_ID, COMIC_URL)
        self.assertEqual((card["game"], card["name"], card["set"]), ("CMC", "Sample Hero #12 (1990)", "Sample Hero & Friends"))
        self.assertEqual((card["price"], card["source"], card["uri"]), (40.0, "PriceCharting", COMIC_URL))
        self.assertTrue(card["image"].endswith("/240.jpg"))
        self.assertEqual(card["card_line"], COMIC_LINE)
        self.assertEqual(card["grade_prices"], {"2.0": 8.0, "8.0": 60.0, "9.0": 90.0, "9.8": 1250.5, "10.0": 4000.0})

    def test_a_different_page_is_never_used(self):
        for page in ("<h1>Search results</h1><a href='/search-products?q=x'>", comic_page("other-hero")):
            with self.subTest(page=page[:40]), self.assertRaises(ValueError):
                comic_page_to_card(page, COMIC_ID, COMIC_URL)

    def test_search_needs_a_link(self):
        with self.assertRaises(ValueError):
            search_cards("CMC", "sample hero 12")
        with patch("tcg_tracker.pricing.request_text", return_value=comic_page()) as request:
            results = search_cards("cmc", COMIC_URL)
        self.assertEqual(request.call_args.args[0], COMIC_URL)
        self.assertEqual([card["card_line"] for card in results], [COMIC_LINE])


class ComicGradedPriceTests(unittest.TestCase):
    PRICES = {"2.0": 8.0, "8.0": 60.0, "9.0": 90.0, "9.8": 1250.5, "10.0": 4000.0}

    def price(self, grade):
        return comic_graded_price({"game": "CMC", "grade": grade, "grade_prices": self.PRICES, "uri": COMIC_URL})

    def test_listed_grades_are_exact(self):
        self.assertEqual(self.price("9.8"), {"graded_market": 1250.5, "graded_uri": COMIC_URL, "graded_note": ""})
        self.assertEqual(self.price("10.0")["graded_market"], 4000.0)

    def test_unlisted_grades_use_the_next_lower_listed_grade(self):
        self.assertEqual(
            (self.price("9.9")["graded_market"], self.price("9.9")["graded_note"]),
            (1250.5, "Nearest listed grade: 9.8"),
        )
        self.assertEqual(self.price("8.5")["graded_market"], 60.0)
        self.assertIsNone(self.price("1.8")["graded_market"])

    def test_other_label_types_get_the_universal_price_with_a_note(self):
        found = self.price("9.6 SIGNATURE")
        self.assertEqual(found["graded_market"], 90.0)
        self.assertEqual(
            found["graded_note"],
            "Nearest listed grade: 9.0 · Universal-label price; enter your own value for a Signature label",
        )


class ComicRefreshTests(unittest.TestCase):
    def fetch(self, line, page=None):
        with patch("tcg_tracker.pricing.request_text", return_value=page or comic_page()) as request:
            card = fetch_entry(parse_collection_line(line, "CMC"))
        return card, request

    def test_raw_comic_uses_the_ungraded_price(self):
        card, _ = self.fetch(f"{COMIC_LINE} | 25.00")
        self.assertEqual((card["value"], card["profit_loss"], card["graded_basis"]), (40.0, 15.0, ""))

    def test_slab_is_priced_from_the_same_page(self):
        card, request = self.fetch(f"2x {COMIC_LINE} {{CGC 9.8}} | 1000.00")
        self.assertEqual(request.call_count, 1)
        self.assertEqual((card["unit_value"], card["value"], card["graded_basis"]), (1250.5, 2501.0, "market"))
        self.assertEqual(card["profit_loss"], 501.0)

    def test_own_value_wins(self):
        card, _ = self.fetch(f"{COMIC_LINE} {{CGC 9.8 SIGNATURE = 2000}}")
        self.assertEqual((card["value"], card["graded_basis"]), (2000.0, "own"))

    def test_comic_without_a_link_fails_and_keeps_its_last_price(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "my_cards.txt").write_text(
                f"[CMC] {COMIC_LINE} {{CGC 9.8}}\n[CMC] Untracked Comic #1\n", encoding="utf-8"
            )
            store = TrackerStore(folder)
            with (
                patch("tcg_tracker.pricing.request_text", return_value=comic_page()),
                patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
            ):
                state = refresh_collection(store, today=date(2026, 12, 1))
            self.assertEqual(state["cards"][0]["value"], 1250.5)
            self.assertIn("PriceCharting link", state["failures"][0]["error"])
            with (
                patch("tcg_tracker.pricing.request_text", side_effect=OSError("down")),
                patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
            ):
                card = refresh_collection(store, today=date(2026, 12, 2))["cards"][0]
            self.assertEqual((card["value"], card["stale"]), (1250.5, True))


class ComicAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "my_cards.txt"
        self.file.write_text("", encoding="utf-8")
        self.app = create_app({"TESTING": True, "DATA_DIR": self.dir, "DISABLE_NETWORK": True})
        self.client = self.app.test_client()

    def lines(self):
        return self.file.read_text(encoding="utf-8").splitlines()

    def refresh(self):
        with (
            patch("tcg_tracker.pricing.request_text", return_value=comic_page()),
            patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
        ):
            return refresh_collection(TrackerStore(self.dir), today=date(2026, 12, 1))

    def test_adding_a_graded_comic_and_showing_it(self):
        payload = {"game": "CMC", "card_line": COMIC_LINE, "grader": "CGC", "grade": "9.8", "label_type": "", "cert": "123"}
        self.assertEqual(self.client.post("/api/add-card", json=payload).status_code, 200)
        self.assertEqual(self.lines(), [f"[CMC] {COMIC_LINE} {{CGC 9.8 #123}}"])
        bad = {**payload, "grade": "10 PRISTINE", "cert": ""}
        self.assertEqual(self.client.post("/api/add-card", json=bad).status_code, 400)

        self.refresh()
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-grader="CGC" data-grade="9.8" data-comic="yes" data-label-type="UNIVERSAL"', page)
        self.assertIn("$1,250.50", page)
        self.assertIn('<option value="CMC">Comics</option>', page)

    def test_sealing_a_raw_comic_prices_it_without_another_lookup(self):
        self.file.write_text(f"[CMC] {COMIC_LINE}\n", encoding="utf-8")
        self.refresh()
        self.app.config["DISABLE_NETWORK"] = False
        with patch("tcg_tracker.pricing.request_text", side_effect=OSError("offline")):
            response = self.client.post(
                f"/api/cards/{card_identity('CMC', COMIC_LINE)}/grade",
                json={"grader": "CBCS", "grade": "9.9 SIGNATURE"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.lines(), [f"[CMC] {COMIC_LINE} {{CBCS 9.9 SIGNATURE}}"])
        detail = self.client.get(f"/api/cards/{response.get_json()['card_id']}").get_json()
        self.assertEqual((detail["value"], detail["grade_label"], detail["label_type"]), (1250.5, "MINT SIGNATURE", "SIGNATURE"))
        self.assertTrue(detail["graded_note"].startswith("Nearest listed grade: 9.8"))


class ComicImportTests(unittest.TestCase):
    def test_csv_comic_rows(self):
        rows = parse_collection_csv(
            b"Category,Name,Grader,Grade\n"
            b"Comics,A # a/a-1,CGC,9.8\nComic Books,B # b/b-1,,CBCS 10.0\nComics,C # c/c-1,PSA,9.8\n"
        )
        self.assertEqual(
            [(row["game"], row["grader"], row["valid"]) for row in rows],
            [("CMC", "CGC", True), ("CMC", "CBCS", True), ("CMC", "PSA", False)],
        )


if __name__ == "__main__":
    unittest.main()
