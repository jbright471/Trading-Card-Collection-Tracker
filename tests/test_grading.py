import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import create_app
from tcg.cards import process_file
from tcg.main import unit_prices
from tcg_tracker.core import build_card_line, card_identity, parse_collection_line
from tcg_tracker.grading import make_slab
from tcg_tracker.importer import parse_collection_csv
from tcg_tracker.pricing import fetch_entry, refresh_collection
from tcg_tracker.storage import TrackerStore

MARKET = {"game": "PKM", "name": "Lucario", "price": 20.0, "currency": "USD", "source": "Test"}


class SlabLineTests(unittest.TestCase):
    def test_full_slab_line_round_trips(self):
        line = "Lucario #sv04.5-174 (Foil) [LP] {PSA 10 #12345678 = 120.00} | 40.00"
        entry = parse_collection_line(line, "PKM")

        self.assertEqual(entry.name, "Lucario #sv04.5-174")
        self.assertEqual((entry.finish, entry.condition, entry.buy_price), ("foil", "LP", 40.0))
        self.assertEqual(entry.slab, make_slab("PSA", "10", "12345678", 120))
        self.assertEqual(build_card_line(entry.name, 1, "foil", "40.00", "LP", entry.slab), line)

    def test_company_specific_labels(self):
        self.assertEqual(make_slab("psa", "10").label, "GEM MT")
        self.assertEqual(make_slab("BGS", "10 black").label, "BLACK LABEL")
        self.assertEqual(make_slab("CGC", "10 pristine").label, "PRISTINE")
        self.assertIsNone(make_slab("", ""))

    def test_invalid_slabs_are_rejected(self):
        for args in (
            ("PSA", "9.5"),
            ("PSA", "11"),
            ("NOPE", "10"),
            ("PSA", "10", "a}b"),
            ("PSA", "10", "", -1),
            ("PSA", "10", "", "nan"),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_slab(*args)

    def test_unrecognized_braces_do_not_break_the_collection(self):
        entry = parse_collection_line("Odd Card {PSA 99} #1", "MTG")
        self.assertIsNone(entry.slab)
        self.assertEqual(entry.name, "Odd Card {PSA 99} #1")


class SlabValueTests(unittest.TestCase):
    def fetch(self, line, **market):
        with patch("tcg_tracker.pricing.fetch_pokemon", return_value={**MARKET, **market}):
            return fetch_entry(parse_collection_line(line, "PKM"))

    def test_graded_value_replaces_market_price(self):
        card = self.fetch("2x Lucario #1 [LP] {PSA 10 = 120.00} | 40.00")
        self.assertEqual((card["price"], card["unit_value"], card["value"]), (20.0, 120.0, 240.0))
        self.assertEqual(card["profit_loss"], 160.0)

    def test_slab_without_value_uses_full_ungraded_price(self):
        self.assertEqual(self.fetch("Lucario #1 [LP] {PSA 10}")["value"], 20.0)
        self.assertEqual(self.fetch("Lucario #1 [LP]")["value"], 17.0)

    def test_graded_value_is_usd_and_works_without_a_market_price(self):
        card = self.fetch("Lucario #1 {PSA 10 = 120}", price=None, currency="EUR")
        self.assertEqual(
            (card["value"], card["currency"], card["market_currency"]), (120.0, "USD", "EUR")
        )


class GradeCardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "my_cards.txt"
        self.app = create_app({"TESTING": True, "DATA_DIR": self.dir, "DISABLE_NETWORK": True})
        self.client = self.app.test_client()

    def collect(self, *lines):
        self.file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        store = TrackerStore(self.dir)
        with (
            patch("tcg_tracker.pricing.fetch_pokemon", side_effect=lambda *_: dict(MARKET)),
            patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
        ):
            refresh_collection(store, today=date(2026, 12, 1))
        return store

    def grade(self, line, **payload):
        return self.client.post(f"/api/cards/{card_identity('PKM', line)}/grade", json=payload)

    def lines(self):
        return self.file.read_text(encoding="utf-8").splitlines()

    def test_grading_one_copy_splits_the_stack_and_prices_both(self):
        store = self.collect("[PKM] 3x Lucario #1 | 5.00", "[PKM] Pikachu #2")
        response = self.grade(
            "3x Lucario #1 | 5.00", grader="PSA", grade="10", graded_value="120", copies=1
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.lines(),
            [
                "[PKM] 2x Lucario #1 | 5.00",
                "[PKM] Pikachu #2",
                "[PKM] Lucario #1 {PSA 10 = 120.00} | 5.00",
            ],
        )
        self.assertEqual(
            [card["value"] for card in store.load_state()["cards"]], [40.0, 20.0, 120.0]
        )
        detail = self.client.get(f"/api/cards/{response.get_json()['card_id']}").get_json()
        self.assertEqual((detail["grade_label"], detail["profit_loss"]), ("GEM MT", 115.0))

    def test_cracking_rejoins_the_raw_stack(self):
        store = self.collect(
            "[PKM] 2x Lucario #1 | 0.00", "[PKM] Lucario #1 {PSA 10 = 120.00} | 0.00"
        )
        response = self.grade("Lucario #1 {PSA 10 = 120.00} | 0.00", grader="")

        self.assertEqual(response.get_json()["status"], "cracked")
        self.assertEqual(self.lines(), ["[PKM] 3x Lucario #1 | 0.00"])
        self.assertEqual(store.load_state()["total_value"], 60.0)

    def test_revaluing_keeps_history_but_grading_starts_fresh(self):
        store = self.collect("[PKM] Lucario #1")
        graded = self.grade("Lucario #1", grader="PSA", grade="10", graded_value=100)
        self.assertEqual(store.card_detail(graded.get_json()["card_id"])["history"], [])

        store.save_card_history(store.load_state()["cards"], today=date(2026, 12, 2))
        revalued = self.grade(
            "Lucario #1 {PSA 10 = 100.00}", grader="PSA", grade="10", graded_value=130
        )
        history = store.card_detail(revalued.get_json()["card_id"])["history"]
        self.assertEqual(history, [{"date": "2026-12-02", "value": 100.0}])

    def test_scheduled_refresh_publishes_graded_values(self):
        store = self.collect("[PKM] Lucario #1 {PSA 10 = 100.00} | 30.00", "[PKM] Lucario #1")
        with (
            patch("tcg_tracker.pricing.fetch_pokemon", side_effect=lambda *_: {**MARKET, "price": None}),
            patch("tcg.cards.REQUEST_DELAY", 0),
        ):
            items, _ = process_file(self.file)
        state = store.publish_scheduled_refresh(items)

        self.assertEqual([item["price_str"] for item in items], ["100.00", "N/A"])
        slab = state["cards"][0]
        self.assertEqual((slab["grader"], slab["value"], slab["profit_loss"]), ("PSA", 100.0, 70.0))

    def test_scheduled_history_records_one_card_not_the_stack(self):
        self.collect("[PKM] 2x Lucario #1")
        with (
            patch("tcg_tracker.pricing.fetch_pokemon", side_effect=lambda *_: dict(MARKET)),
            patch("tcg.cards.REQUEST_DELAY", 0),
        ):
            items, _ = process_file(self.file)
        self.assertEqual(items[0]["price_str"], "40.00")
        self.assertEqual(unit_prices(items), {"PKM|2x Lucario #1": "20.00"})

    def test_zero_purchase_price_survives_a_partial_sale(self):
        self.collect("[PKM] 2x Lucario #1 | 0.00")
        card_id = card_identity("PKM", "2x Lucario #1 | 0.00")
        self.client.post(f"/api/cards/{card_id}/sell", json={"quantity": 1, "unit_price": 5})
        self.assertEqual(self.lines(), ["[PKM] Lucario #1 | 0.00"])

    def test_editing_a_slab_keeps_its_grade(self):
        self.collect("[PKM] Lucario #1 {PSA 10 #77 = 100.00}")
        card_id = card_identity("PKM", "Lucario #1 {PSA 10 #77 = 100.00}")
        self.client.patch(f"/api/cards/{card_id}", json={"buy_price": "30"})
        self.assertEqual(self.lines(), ["[PKM] Lucario #1 {PSA 10 #77 = 100.00} | 30.00"])

    def test_bad_requests_change_nothing(self):
        lines = ["[PKM] 2x Lucario #1", "[PKM] Pikachu #2 {PSA 9 #77}"]
        self.collect(*lines)
        for payload in (
            {"grader": ""},
            {"grader": "PSA", "grade": "12"},
            {"grader": "PSA", "grade": "10", "copies": 5},
            {"grader": "PSA", "grade": "10", "cert": "1", "copies": 2},
            {"grader": "PSA", "grade": "10", "cert": "77", "copies": 1},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.grade("2x Lucario #1", **payload).status_code, 400)
        self.assertEqual(self.grade("Missing", grader="PSA", grade="10").status_code, 404)
        self.assertEqual(self.lines(), lines)

    def test_add_page_accepts_a_slab_and_dashboard_shows_it(self):
        self.collect("[PKM] Pikachu #2")
        payload = {
            "game": "PKM",
            "card_line": "Lucario #1",
            "grader": "BGS",
            "grade": "9.5",
            "graded_value": "80",
        }
        self.assertEqual(self.client.post("/api/add-card", json=payload).status_code, 200)
        self.assertEqual(self.lines()[-1], "[PKM] Lucario #1 {BGS 9.5 = 80.00}")
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-grader="BGS" data-grade="9.5"', page)
        self.assertIn("$80.00", page)


class SlabImportTests(unittest.TestCase):
    def test_csv_grades_accept_split_combined_and_raw(self):
        rows = parse_collection_csv(
            b"Game,Name,Grader,Grade\n"
            b"PKM,A,PSA,10.0\nPKM,B,,BGS 9.5\nPKM,C,,Raw\nPKM,D,PSA,99\nPKM,E,,9\n"
        )
        self.assertEqual(
            [(row["grader"], row["grade"], row["valid"]) for row in rows],
            [
                ("PSA", "10", True),
                ("BGS", "9.5", True),
                ("", "", True),
                ("PSA", "99", False),
                ("GRADED", "9", True),
            ],
        )


if __name__ == "__main__":
    unittest.main()
