import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import dashboard_context
from tcg import main
from tcg_tracker.storage import TrackerStore, entry_to_card


class ScheduledRefreshIntegrationTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
