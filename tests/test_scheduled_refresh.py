import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import dashboard_context
from tcg import cards, main, wishlist
from tcg_tracker.storage import TrackerStore, entry_to_card


class ScheduledRefreshIntegrationTests(unittest.TestCase):
    def test_scheduled_entries_preserve_condition_bearing_collection_semantics(self):
        with tempfile.TemporaryDirectory() as directory:
            collection_path = Path(directory) / "my_cards.txt"
            collection_path.write_text(
                "[MTG] 3x Lightning Bolt #150 (Foil) [LP] | 1.50\n"
                "[YGO] 2x Dark Magician #LOB-005 (Foil) [MP] | 2.25\n"
                "[PKM] Pikachu #base1-58 [HP] | 0.75\n",
                encoding="utf-8",
            )

            def provider_card(game, entry=None):
                return {
                    "game": game,
                    "name": entry.name if entry else "Provider card",
                    "set": "Exact set",
                    "price": "10.00",
                    "currency": "USD",
                    "source": "Test provider",
                    "image": "",
                    "uri": "#",
                    "quantity": entry.quantity if entry else 1,
                    "finish": entry.finish if entry else "regular",
                    "condition": entry.condition if entry else "NM",
                    "buy_price": entry.buy_price if entry else None,
                    "value": 10.0,
                    "profit_loss": None,
                }

            with (
                patch.object(
                    cards,
                    "fetch_entry",
                    side_effect=lambda entry, today=None: provider_card(entry.game, entry),
                ),
                patch.object(cards.time, "sleep"),
            ):
                results, _attempted = cards.process_file(collection_path)

            by_game = {item["data"]["game"]: item for item in results}
            self.assertEqual(by_game["MTG"]["quantity"], 3)
            self.assertEqual(by_game["MTG"]["finish"], "foil")
            self.assertEqual(by_game["MTG"]["condition"], "LP")
            self.assertEqual(by_game["MTG"]["buy_price"], 1.50)
            self.assertEqual(by_game["YGO"]["quantity"], 2)
            self.assertEqual(by_game["YGO"]["finish"], "foil")
            self.assertEqual(by_game["YGO"]["condition"], "MP")
            self.assertEqual(by_game["YGO"]["buy_price"], 2.25)
            self.assertEqual(by_game["PKM"]["quantity"], 1)
            self.assertEqual(by_game["PKM"]["finish"], "regular")
            self.assertEqual(by_game["PKM"]["condition"], "HP")
            self.assertEqual(by_game["PKM"]["buy_price"], 0.75)

    def test_scheduled_entries_use_exact_collector_identity_for_every_game(self):
        with tempfile.TemporaryDirectory() as directory:
            collection_path = Path(directory) / "my_cards.txt"
            collection_path.write_text(
                "[MTG] Lightning Bolt #150\n"
                "[YGO] Dark Magician #LOB-005\n"
                "[PKM] Pikachu #base1-58\n",
                encoding="utf-8",
            )

            def fetched_card(entry, today=None):
                return {
                    "game": entry.game,
                    "name": entry.name,
                    "set": "Exact set",
                    "price": "10.00",
                    "currency": "USD",
                    "source": "Test provider",
                    "image": "",
                    "uri": "#",
                    "quantity": entry.quantity,
                    "finish": entry.finish,
                    "condition": entry.condition,
                    "buy_price": entry.buy_price,
                    "value": 10.0,
                    "profit_loss": None,
                }

            with (
                patch.object(cards, "fetch_entry", side_effect=fetched_card) as fetcher,
                patch.object(cards.time, "sleep"),
            ):
                cards.process_file(collection_path)

            self.assertEqual(
                [call.args[0].name for call in fetcher.call_args_list],
                ["Lightning Bolt #150", "Dark Magician #LOB-005", "Pikachu #base1-58"],
            )

    def test_scheduled_missing_no_cache_result_leaves_portfolio_history_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            collection_path = data_dir / "my_cards.txt"
            collection_path.write_text("Missing Card #404\n", encoding="utf-8")
            history_path = data_dir / "price_history.csv"
            original_history = "2026-08-23,42.00\n"
            history_path.write_text(original_history, encoding="utf-8")

            def misleading_history_write(total):
                history_path.write_text(f"2026-08-24,{total:.2f}\n", encoding="utf-8")

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "COLLECTION_FILE", str(collection_path)),
                patch.object(main, "LAST_RUN_PRICES", str(data_dir / "last_run_prices.json")),
                patch.object(main, "LAST_RUN_DATA", str(data_dir / "last_run_data.json")),
                patch.object(main, "process_file", return_value=([], {"MTG|Missing Card #404"})),
                patch.object(main, "write_excel"),
                patch.object(main, "update_history_and_graph", side_effect=misleading_history_write),
                patch.object(main, "process_wishlist", return_value=[]),
                patch.object(main, "send_deal_alert"),
                patch.object(main, "save_card_history"),
                patch.object(main, "load_card_history", return_value={}),
                patch.object(main, "compute_daily_movers", return_value={}),
                patch.object(main, "load_value_history", return_value=[]),
                patch.object(main, "compute_today_delta", return_value=(None, None)),
                patch.object(main, "compute_gainers_losers", return_value=([], [])),
                patch.object(main, "generate_html_report"),
            ):
                main.run()

            self.assertEqual(history_path.read_text(encoding="utf-8"), original_history)

    def test_scheduled_refresh_does_not_overlap_an_active_web_refresh(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            collection_path = data_dir / "my_cards.txt"
            collection_path.write_text("Lightning Bolt #150\n", encoding="utf-8")
            store = TrackerStore(data_dir, collection_file=collection_path)
            store.refresh_lock_path.write_text("web-owner", encoding="utf-8")
            web_status = {
                "state": "running",
                "phase": "collection",
                "current": 1,
                "total": 2,
                "message": "Refreshing collection",
                "source": "web",
            }
            store.save_refresh_status(web_status)

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "COLLECTION_FILE", str(collection_path)),
                patch.object(main, "process_file", side_effect=AssertionError("overlapping writer")) as process,
            ):
                with self.assertRaisesRegex(RuntimeError, "already in progress"):
                    main.run()

            process.assert_not_called()
            self.assertEqual(store.read_refresh_status(), web_status)

    def test_scheduled_refresh_publishes_bounded_running_and_error_status(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            collection_path = data_dir / "my_cards.txt"
            collection_path.write_text("Lightning Bolt #150\n", encoding="utf-8")
            store = TrackerStore(data_dir, collection_file=collection_path)
            observed_running = {}

            def fail_after_status(*_args, **_kwargs):
                observed_running.update(store.read_refresh_status())
                raise RuntimeError("x" * 600)

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "COLLECTION_FILE", str(collection_path)),
                patch.object(main, "LAST_RUN_PRICES", str(data_dir / "last_run_prices.json")),
                patch.object(main, "LAST_RUN_DATA", str(data_dir / "last_run_data.json")),
                patch.object(main, "process_file", side_effect=fail_after_status),
            ):
                with self.assertRaises(RuntimeError):
                    main.run()

            status = store.read_refresh_status()
            self.assertEqual(observed_running["state"], "running")
            self.assertEqual(observed_running["source"], "scheduled")
            self.assertLessEqual(observed_running["current"], observed_running["total"])
            self.assertEqual(status["state"], "error")
            self.assertEqual(status["source"], "scheduled")
            self.assertEqual(len(status["message"]), 500)
            self.assertLessEqual(status["current"], status["total"])
            self.assertFalse(store.refresh_lock_path.exists())

    def test_scheduled_run_replaces_existing_web_snapshot_for_every_dashboard_surface(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            collection_path = data_dir / "my_cards.txt"
            collection_path.write_text("2x Lightning Bolt #150\n", encoding="utf-8")
            (data_dir / "wishlist.txt").write_text(
                "Lightning Bolt #150 | < 4.00\n", encoding="utf-8"
            )
            store = TrackerStore(data_dir, collection_file=collection_path)

            old_card = entry_to_card(store.read_entries()[0])
            old_card.update(
                {
                    "name": "Old web snapshot",
                    "price": 1.0,
                    "unit_value": 1.0,
                    "value": 2.0,
                    "price_as_of": "2026-01-01",
                    "stale": False,
                }
            )
            store.save_state(
                {
                    "last_updated": "2026-01-01",
                    "total_value": 2.0,
                    "cards": [old_card],
                    "failures": [],
                }
            )
            store.save_refresh_status(
                {"state": "complete", "message": "Web refresh complete", "source": "web"}
            )
            store.save_wishlist_cache(
                [
                    {
                        "game": "MTG",
                        "card_line": "Lightning Bolt #150",
                        "current_price": 9.0,
                        "target_price": 4.0,
                        "operator": "<",
                        "is_deal": False,
                    }
                ],
                today=date(2026, 1, 1),
            )

            scheduled_item = {
                "data": {
                    "game": "MTG",
                    "name": "Lightning Bolt",
                    "set": "Foundations",
                    "price": "12.50",
                    "currency": "USD",
                    "source": "Scryfall",
                    "image": "https://example.test/new-card.jpg",
                    "uri": "https://example.test/new-card",
                },
                "quantity": 2,
                "price_str": "25.00",
                "profit_loss": None,
                "sort_val": 25.0,
                "is_foil": False,
                "card_key": "MTG|2x Lightning Bolt #150",
            }

            def write_excel(*_args):
                store.excel_path.write_bytes(b"scheduled workbook")

            def update_history(total):
                store.history_path.write_text(
                    f"2026-01-01,2.00\n{date.today().isoformat()},{total:.2f}\n",
                    encoding="utf-8",
                )

            def refresh_wishlist():
                store.save_wishlist_cache(
                    [
                        {
                            "game": "MTG",
                            "card_line": "Lightning Bolt #150",
                            "name": "Lightning Bolt",
                            "current_price": 3.25,
                            "target_price": 4.0,
                            "target_label": "< 4.00",
                            "operator": "<",
                            "is_deal": True,
                        }
                    ]
                )
                return [{"is_deal": True}]

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "COLLECTION_FILE", str(collection_path)),
                patch.object(main, "LAST_RUN_PRICES", str(data_dir / "last_run_prices.json")),
                patch.object(main, "LAST_RUN_DATA", str(data_dir / "last_run_data.json")),
                patch.object(main, "process_file", return_value=([scheduled_item], {scheduled_item["card_key"]})),
                patch.object(main, "write_excel", side_effect=write_excel),
                patch.object(main, "update_history_and_graph", side_effect=update_history),
                patch.object(main, "process_wishlist", side_effect=refresh_wishlist),
                patch.object(main, "send_deal_alert"),
                patch.object(main, "save_card_history"),
                patch.object(main, "load_card_history", return_value={}),
                patch.object(main, "compute_daily_movers", return_value={}),
                patch.object(main, "load_value_history", return_value=[]),
                patch.object(main, "compute_today_delta", return_value=(None, None)),
                patch.object(main, "compute_gainers_losers", return_value=([], [])),
                patch.object(main, "generate_html_report"),
            ):
                main.run()

            context = dashboard_context(store)
            self.assertEqual(context["cards"][0]["name"], "Lightning Bolt")
            self.assertEqual(context["total_value"], 25.0)
            self.assertEqual(context["status"]["state"], "ok")
            self.assertEqual(context["snapshot"]["freshness"], "Current")
            self.assertEqual(context["wishlist"][0]["current_price"], 3.25)
            self.assertTrue(context["wishlist"][0]["is_deal"])
            self.assertTrue(context["excel_available"])
            self.assertEqual(store.read_refresh_status()["source"], "scheduled")
            self.assertEqual(store.read_refresh_status()["state"], "complete")


class ComposeConfigurationTests(unittest.TestCase):
    def test_compose_passes_every_documented_alert_and_history_setting(self):
        root = Path(__file__).resolve().parents[1]
        compose = (root / "compose.yml").read_text(encoding="utf-8")
        env_example = (root / ".env.example").read_text(encoding="utf-8")
        expected = {
            "DISCORD_WEBHOOK_URL": "",
            "ALERT_THRESHOLD_PERCENT": "10.0",
            "WISHLIST_COOLDOWN_DAYS": "7",
            "HISTORY_RETENTION_DAYS": "90",
        }

        for name, default in expected.items():
            self.assertIn(f"{name}=", env_example)
            self.assertIn(f"{name}: ${{{name}:-{default}}}", compose)


class ScheduledWishlistTests(unittest.TestCase):
    def test_process_wishlist_fetches_via_unified_engine_and_detects_deals(self):
        import json

        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            wishlist_file = data_dir / "wishlist.txt"
            wishlist_file.write_text(
                "Lightning Bolt #150 | < 2.00\n"
                "[YGO] Dark Magician | <= 10.00\n"
                "[PKM] Pikachu #base1-58 | < 15.00\n"
                "Broken Card | < 1.00\n",
                encoding="utf-8",
            )
            cache_file = data_dir / "wishlist_cache.json"
            alerted_file = data_dir / "wishlist_alerted.json"

            def mock_fetch(entry, today=None):
                if entry.name == "Broken Card":
                    raise ValueError("Simulated network timeout")
                prices = {
                    "Lightning Bolt #150": 1.50,
                    "Dark Magician": 12.00,
                    "Pikachu #base1-58": 14.50,
                }
                price = prices.get(entry.name, 10.0)
                return {
                    "game": entry.game,
                    "name": entry.name,
                    "set": "Sample Set",
                    "price": price,
                    "unit_value": price,
                    "image": "https://example.com/img.png",
                    "uri": "https://example.com/card",
                }

            with (
                patch.object(wishlist, "WISHLIST_FILE", str(wishlist_file)),
                patch.object(wishlist, "WISHLIST_CACHE_FILE", str(cache_file)),
                patch.object(wishlist, "WISHLIST_ALERTED_FILE", str(alerted_file)),
                patch.object(wishlist, "fetch_entry", side_effect=mock_fetch),
                patch.object(wishlist.time, "sleep"),
            ):
                items = wishlist.process_wishlist()

            self.assertEqual(len(items), 3)
            self.assertTrue(items[0]["is_deal"])
            self.assertEqual(items[0]["savings"], 0.50)
            self.assertTrue(items[0]["needs_alert"])
            self.assertEqual(items[0]["data"]["game"], "MTG")

            self.assertFalse(items[1]["is_deal"])
            self.assertEqual(items[1]["data"]["game"], "YGO")

            self.assertTrue(items[2]["is_deal"])
            self.assertEqual(items[2]["savings"], 0.50)
            self.assertTrue(items[2]["needs_alert"])
            self.assertEqual(items[2]["data"]["game"], "PKM")

            self.assertTrue(cache_file.exists())
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
            self.assertEqual(len(cache["items"]), 4)
            broken = next(item for item in cache["items"] if item["name"] == "Broken Card")
            self.assertIsNone(broken["current_price"])


if __name__ == "__main__":
    unittest.main()
