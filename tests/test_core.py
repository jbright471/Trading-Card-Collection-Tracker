import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from tcg_tracker.core import (
    build_card_line,
    get_refresh_status,
    parse_collection_line,
    safe_html,
    update_history,
)
from tcg_tracker.pricing import (
    fetch_entry,
    fetch_mtg,
    fetch_ygo,
    pokemon_price,
    refresh_collection,
    refresh_wishlist,
    request_json,
    scryfall_to_card,
    target_is_met,
)
from tcg_tracker.storage import TrackerStore


class CardLineTests(unittest.TestCase):
    def test_parse_collection_line_reads_quantity_finish_and_buy_price(self):
        entry = parse_collection_line("3x Lightning Bolt #150 (Foil) [LP] | 1.50", "MTG")

        self.assertEqual(entry.game, "MTG")
        self.assertEqual(entry.name, "Lightning Bolt #150")
        self.assertEqual(entry.quantity, 3)
        self.assertEqual(entry.finish, "foil")
        self.assertEqual(entry.condition, "LP")
        self.assertEqual(entry.buy_price, 1.50)

    def test_build_card_line_keeps_quantity_finish_and_buy_price(self):
        line = build_card_line(
            "Lightning Bolt #150",
            quantity=3,
            finish="foil",
            buy_price="1.50",
        )

        self.assertEqual(line, "3x Lightning Bolt #150 (Foil) | 1.50")

    def test_build_card_line_omits_empty_optional_fields(self):
        line = build_card_line(
            "Dark Magician",
            quantity=1,
            finish="regular",
            buy_price="",
        )

        self.assertEqual(line, "Dark Magician")

    def test_build_card_line_keeps_non_default_condition(self):
        line = build_card_line(
            "Dark Magician",
            quantity=1,
            finish="regular",
            buy_price="",
            condition="LP",
        )

        self.assertEqual(line, "Dark Magician [LP]")

    def test_parse_collection_line_detects_variant_foil_labels(self):
        entry = parse_collection_line("Lightning Bolt (Borderless Foil) #150", "MTG")

        self.assertEqual(entry.name, "Lightning Bolt #150")
        self.assertEqual(entry.finish, "foil")


class HistoryGuardrailTests(unittest.TestCase):
    def test_update_history_skips_refresh_when_too_many_cards_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "price_history.csv"
            path.write_text("2026-06-22,100.00\n", encoding="utf-8")

            result = update_history(
                path,
                total_value=20,
                today=date(2026, 6, 23),
                failed_cards=4,
                total_cards=5,
            )

            self.assertFalse(result.updated)
            self.assertIn("failure rate", result.reason)
            self.assertEqual(path.read_text(encoding="utf-8"), "2026-06-22,100.00\n")

    def test_update_history_replaces_same_day_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "price_history.csv"
            path.write_text("2026-06-23,100.00\n", encoding="utf-8")

            result = update_history(
                path,
                total_value=125.25,
                today=date(2026, 6, 23),
                failed_cards=0,
                total_cards=5,
            )

            self.assertTrue(result.updated)
            self.assertEqual(path.read_text(encoding="utf-8"), "2026-06-23,125.25\n")


class StatusTests(unittest.TestCase):
    def test_refresh_status_marks_stale_data(self):
        status = get_refresh_status(
            last_updated="2026-05-14",
            today=date(2026, 6, 23),
            stale_after_days=2,
        )

        self.assertEqual(status["state"], "stale")
        self.assertEqual(status["days_old"], 40)


class HtmlSafetyTests(unittest.TestCase):
    def test_safe_html_escapes_user_and_api_text(self):
        self.assertEqual(
            safe_html('<script>alert("x")</script>'),
            "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;",
        )


class PricingHelperTests(unittest.TestCase):
    def test_target_operators(self):
        self.assertTrue(target_is_met(5.0, "<", 10.0))
        self.assertTrue(target_is_met(10.0, "<=", 10.0))
        self.assertTrue(target_is_met(11.0, ">", 10.0))
        self.assertTrue(target_is_met(10.0, ">=", 10.0))
        self.assertFalse(target_is_met(None, "<", 10.0))

    def test_pokemon_price_prefers_tcgplayer_market(self):
        card = {
            "pricing": {
                "tcgplayer": {
                    "holofoil": {"marketPrice": 12.34},
                }
            }
        }

        self.assertEqual(pokemon_price(card), 12.34)

    def test_refresh_wishlist_writes_price_and_image_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TrackerStore(tmp)
            store.wishlist_path.write_text(
                "Lightning Bolt #150 | < 2.00\n",
                encoding="utf-8",
            )
            card = {
                "name": "Lightning Bolt",
                "set": "Core Set",
                "price": "1.50",
                "image": "https://example.test/lightning-bolt.jpg",
                "uri": "https://example.test/lightning-bolt",
            }

            with (
                patch("tcg_tracker.pricing.fetch_entry", return_value=card),
                patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
            ):
                result = refresh_wishlist(store, today=date(2026, 7, 26))

            cache = json.loads(store.wishlist_cache_path.read_text(encoding="utf-8"))
            self.assertEqual(result["failures"], [])
            self.assertEqual(cache["last_updated"], "2026-07-26")
            self.assertEqual(cache["items"][0]["current_price"], 1.5)
            self.assertTrue(cache["items"][0]["is_deal"])
            self.assertEqual(cache["items"][0]["image"], card["image"])

    def test_scryfall_etched_finish_uses_etched_price(self):
        card = scryfall_to_card(
            {
                "name": "Test Card",
                "prices": {"usd": "2.00", "usd_foil": "4.00", "usd_etched": "6.00"},
            },
            finish="etched",
        )

        self.assertEqual(card["price"], "6.00")
        self.assertEqual(card["price_finish"], "etched")

    def test_fetch_mtg_prefers_collector_number_lookup(self):
        selected_printing = {
            "name": "Settle the Wreckage",
            "collector_number": "2372",
            "prices": {"usd_foil": "9.50"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [selected_printing]},
        ) as requester:
            card = fetch_mtg("Settle the Wreckage # 2372", finish="foil")

        self.assertIn("cn%3A%222372%22", requester.call_args.args[0])
        self.assertEqual(card["card_line"], "Settle the Wreckage # 2372")
        self.assertEqual(card["price"], "9.50")

    def test_fetch_mtg_normalizes_zero_padded_numeric_collector_number(self):
        selected_printing = {
            "name": "Boiling Rock Rioter",
            "collector_number": "372",
            "prices": {"usd": "0.20"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [selected_printing]},
        ) as requester:
            card = fetch_mtg("Boiling Rock Rioter #0372")

        self.assertIn("cn%3A%22372%22", requester.call_args.args[0])
        self.assertEqual(card["card_line"], "Boiling Rock Rioter # 372")

    def test_fetch_mtg_omits_printing_variant_annotation_from_exact_name(self):
        selected_printing = {
            "name": "Beastmaster Ascension",
            "collector_number": "39",
            "prices": {"usd_foil": "7.50"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [selected_printing]},
        ) as requester:
            fetch_mtg("Beastmaster Ascension (Borderless) #0039", finish="foil")

        request_url = requester.call_args.args[0]
        self.assertIn("name%3A%22Beastmaster%20Ascension%22", request_url)
        self.assertNotIn("Borderless", request_url)

    def test_fetch_mtg_uses_oracle_name_for_flavor_name_variant(self):
        selected_printing = {
            "name": "Teferi's Protection",
            "flavor_name": "Aang's Shelter",
            "collector_number": "7",
            "prices": {"usd_foil": "50.00"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [selected_printing]},
        ) as requester:
            card = fetch_mtg(
                "Aang's Shelter - Teferi's Protection (Borderless) #0007",
                finish="foil",
            )

        request_url = requester.call_args.args[0]
        self.assertIn("name%3A%22Teferi%27s%20Protection%22", request_url)
        self.assertNotIn("Aang%27s%20Shelter", request_url)
        self.assertEqual(card["name"], "Aang's Shelter")

    def test_fetch_mtg_fails_closed_when_collector_lookup_is_empty(self):
        fuzzy_printing = {
            "name": "Settle the Wreckage",
            "collector_number": "31",
            "prices": {"usd": "1.00"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            side_effect=[{"data": []}, fuzzy_printing],
        ) as requester:
            with self.assertRaisesRegex(ValueError, "collector number 2372"):
                fetch_mtg("Settle the Wreckage # 2372")

        self.assertEqual(requester.call_count, 1)

    def test_fetch_mtg_fails_closed_when_collector_result_mismatches(self):
        mismatched_printing = {
            "name": "Settle the Wreckage",
            "collector_number": "31",
            "prices": {"usd": "1.00"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [mismatched_printing]},
        ) as requester:
            with self.assertRaisesRegex(ValueError, "collector number mismatch"):
                fetch_mtg("Settle the Wreckage # 2372")

        self.assertEqual(requester.call_count, 1)

    def test_fetch_mtg_name_only_request_preserves_fuzzy_lookup(self):
        fuzzy_printing = {
            "name": "Settle the Wreckage",
            "collector_number": "31",
            "prices": {"usd": "1.00"},
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value=fuzzy_printing,
        ) as requester:
            card = fetch_mtg("Settle the Wreckage")

        self.assertIn("/cards/named?fuzzy=", requester.call_args.args[0])
        self.assertEqual(card["card_line"], "Settle the Wreckage # 31")

    def test_fetch_ygo_resolves_the_requested_set_code_exactly(self):
        provider_card = {
            "name": "Dark Magician",
            "card_prices": [{"tcgplayer_price": "12.00"}],
            "card_images": [{"image_url": "https://example.test/card.jpg"}],
            "card_sets": [
                {
                    "set_name": "Starter Deck: Yugi",
                    "set_code": "SDY-006",
                    "set_price": "4.00",
                },
                {
                    "set_name": "Legend of Blue Eyes White Dragon",
                    "set_code": "LOB-005",
                    "set_price": "25.00",
                },
            ],
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [provider_card]},
        ) as requester:
            card = fetch_ygo("Dark Magician #LOB-005")

        self.assertIn("name=Dark%20Magician", requester.call_args.args[0])
        self.assertNotIn("%23LOB-005", requester.call_args.args[0])
        self.assertEqual(card["set"], "Legend of Blue Eyes White Dragon")
        self.assertEqual(card["price"], "25.00")
        self.assertEqual(card["card_line"], "Dark Magician # LOB-005")

    def test_fetch_ygo_fails_closed_when_the_set_code_is_missing(self):
        provider_card = {
            "name": "Dark Magician",
            "card_prices": [{"tcgplayer_price": "12.00"}],
            "card_sets": [{"set_name": "Starter Deck: Yugi", "set_code": "SDY-006"}],
        }
        with patch(
            "tcg_tracker.pricing.request_json",
            return_value={"data": [provider_card]},
        ) as requester:
            with self.assertRaisesRegex(ValueError, "set code LOB-005"):
                fetch_ygo("Dark Magician #LOB-005")

        self.assertEqual(requester.call_count, 1)

    def test_fetch_entry_applies_condition_multiplier(self):
        entry = parse_collection_line("Test Card [LP]", "MTG")
        provider_card = {
            "game": "MTG",
            "name": "Test Card",
            "set": "Test Set",
            "price": "10.00",
            "currency": "USD",
            "source": "Test",
        }

        with patch("tcg_tracker.pricing.fetch_mtg", return_value=provider_card):
            card = fetch_entry(entry, today=date(2026, 7, 29))

        self.assertEqual(card["unit_value"], 8.5)
        self.assertEqual(card["condition_multiplier"], 0.85)

    def test_refresh_collection_retains_last_known_value_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TrackerStore(tmp)
            store.card_file("MTG").write_text("Test Card\n", encoding="utf-8")
            card = store.load_state()["cards"][0]
            card.update({"price": 10.0, "unit_value": 10.0, "value": 10.0, "stale": False})
            store.save_state({"last_updated": "2026-07-28", "cards": [card], "failures": []})

            with (
                patch("tcg_tracker.pricing.fetch_entry", side_effect=RuntimeError("provider down")),
                patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
            ):
                state = refresh_collection(store, today=date(2026, 7, 29))

            self.assertEqual(state["total_value"], 10.0)
            self.assertTrue(state["cards"][0]["stale"])
            self.assertFalse(state["history_updated"])

    def test_collector_lookup_error_retains_last_known_value_as_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TrackerStore(tmp)
            store.card_file("MTG").write_text(
                "Settle the Wreckage # 2372\n", encoding="utf-8"
            )
            card = store.load_state()["cards"][0]
            card.update({"price": 10.0, "unit_value": 10.0, "value": 10.0, "stale": False})
            store.save_state({"last_updated": "2026-07-28", "cards": [card], "failures": []})
            fuzzy_printing = {
                "name": "Settle the Wreckage",
                "collector_number": "31",
                "prices": {"usd": "1.00"},
            }

            with (
                patch(
                    "tcg_tracker.pricing.request_json",
                    side_effect=[RuntimeError("exact lookup unavailable"), fuzzy_printing],
                ) as requester,
                patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0),
            ):
                state = refresh_collection(store, today=date(2026, 7, 29))

            self.assertEqual(requester.call_count, 1)
            self.assertEqual(state["total_value"], 10.0)
            self.assertTrue(state["cards"][0]["stale"])
            self.assertIn("exact lookup unavailable", state["failures"][0]["error"])

    def test_request_json_sends_json_accept_header(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok": true}'
        response.__exit__.return_value = False
        with patch("tcg_tracker.pricing.urllib.request.urlopen", return_value=response) as opener:
            payload = request_json("https://example.test/cards")

        request = opener.call_args.args[0]
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertTrue(payload["ok"])


if __name__ == "__main__":
    unittest.main()
