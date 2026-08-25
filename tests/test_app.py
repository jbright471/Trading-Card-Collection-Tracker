import io
import json
import tempfile
import unittest
from pathlib import Path

from app import create_app


class AppRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.app = create_app(
            {
                "TESTING": True,
                "DATA_DIR": self.data_dir,
                "DISABLE_NETWORK": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_health_endpoint_reports_app_status(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "ok")
        self.assertIn("data", payload)

    def test_add_card_appends_to_game_file(self):
        response = self.client.post(
            "/api/add-card",
            data=json.dumps(
                {
                    "game": "MTG",
                    "card_line": "Lightning Bolt #150",
                    "finish": "foil",
                    "quantity": 2,
                    "buy_price": "1.25",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "added")
        self.assertEqual(
            (self.data_dir / "mtg_cards.txt").read_text(encoding="utf-8"),
            "2x Lightning Bolt #150 (Foil) | 1.25\n",
        )

    def test_add_card_rejects_duplicate_line(self):
        (self.data_dir / "ygo_cards.txt").write_text(
            "Dark Magician\n", encoding="utf-8"
        )

        response = self.client.post(
            "/api/add-card",
            json={"game": "YGO", "card_line": "Dark Magician"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "duplicate")

    def test_add_card_uses_legacy_collection_file_when_present(self):
        (self.data_dir / "my_cards.txt").write_text("Lightning Bolt #150\n", encoding="utf-8")

        response = self.client.post(
            "/api/add-card",
            json={"game": "YGO", "card_line": "Dark Magician"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            (self.data_dir / "my_cards.txt").read_text(encoding="utf-8"),
            "Lightning Bolt #150\n[YGO] Dark Magician\n",
        )

    def test_dashboard_reads_legacy_cached_price_data(self):
        (self.data_dir / "my_cards.txt").write_text("Lightning Bolt #150\n", encoding="utf-8")
        (self.data_dir / "price_history.csv").write_text("2026-06-23,5.50\n", encoding="utf-8")
        (self.data_dir / "last_run_data.json").write_text(
            json.dumps(
                {
                    "MTG|Lightning Bolt #150": {
                        "data": {
                            "game": "MTG",
                            "name": "Lightning Bolt",
                            "set": "Core Set",
                            "price": "5.50",
                            "image": "",
                            "uri": "https://example.test/card",
                        },
                        "quantity": 1,
                        "price_str": "5.50",
                        "profit_loss": None,
                        "sort_val": 5.5,
                        "is_foil": False,
                        "card_key": "MTG|Lightning Bolt #150",
                    }
                }
            ),
            encoding="utf-8",
        )

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Lightning Bolt", body)
        self.assertIn("$5.50", body)

    def test_dashboard_renders_wishlist_cache_images(self):
        (self.data_dir / "wishlist.txt").write_text(
            "Lightning Bolt (Foil) #150 | < 2.00\n",
            encoding="utf-8",
        )
        (self.data_dir / "wishlist_cache.json").write_text(
            json.dumps(
                {
                    "last_updated": "2026-06-23",
                    "items": [
                        {
                            "game": "MTG",
                            "card_line": "Lightning Bolt (Foil) #150",
                            "name": "Lightning Bolt",
                            "set": "Core Set",
                            "image": "https://example.test/lightning-bolt.jpg",
                            "uri": "https://example.test/lightning-bolt",
                            "current_price": 1.5,
                            "target_price": 2,
                            "target_label": "< 2.00",
                            "operator": "<",
                            "is_deal": True,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("https://example.test/lightning-bolt.jpg", body)
        self.assertIn("$1.50", body)
        self.assertIn("Deal", body)
        self.assertIn("wishlist-panel", body)

    def test_dashboard_shows_portfolio_snapshot(self):
        (self.data_dir / "my_cards.txt").write_text("Lightning Bolt #150\n", encoding="utf-8")
        (self.data_dir / "price_history.csv").write_text(
            "2026-06-22,100.00\n2026-06-23,125.25\n", encoding="utf-8"
        )
        (self.data_dir / "last_run_data.json").write_text(
            json.dumps(
                {
                    "MTG|Lightning Bolt #150": {
                        "data": {
                            "game": "MTG",
                            "name": "Lightning Bolt",
                            "set": "Core Set",
                            "price": "5.50",
                            "image": "",
                            "uri": "https://example.test/card",
                        },
                        "quantity": 1,
                        "price_str": "5.50",
                        "profit_loss": None,
                        "sort_val": 5.5,
                        "is_foil": False,
                        "card_key": "MTG|Lightning Bolt #150",
                    }
                }
            ),
            encoding="utf-8",
        )

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("portfolio-snapshot", body)
        self.assertIn("+25.25", body)
        self.assertIn("Top Holding", body)

    def test_dashboard_has_mobile_viewport_and_status_region(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('name="viewport"', body)
        self.assertIn('class="status-strip"', body)
        self.assertIn('id="themeToggle"', body)

    def test_wishlist_targets_are_available_before_first_refresh(self):
        (self.data_dir / "wishlist.txt").write_text(
            "Lightning Bolt #150 | <= $2.00\n",
            encoding="utf-8",
        )

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Target &lt;= $2.00", body)

    def test_data_page_renders_health_and_import_tools(self):
        response = self.client.get("/data")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Data &amp; Activity", body)
        self.assertIn("Preview Import", body)
        self.assertIn("Download Backup", body)

    def test_data_page_renders_product_purchase_without_realized_profit(self):
        self.client.post(
            "/api/transactions",
            json={
                "type": "purchase",
                "name": "Collector Booster Box",
                "quantity": 1,
                "total_amount": 455.88,
            },
        )

        response = self.client.get("/data")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Collector Booster Box", body)
        self.assertIn("$455.88", body)
        self.assertIn('<td class="positive">$0.00</td>', body)

    def test_data_page_renders_transaction_with_null_realized_profit(self):
        self.client.post(
            "/api/transactions",
            json={
                "type": "purchase",
                "name": "Null Profit Purchase",
                "quantity": 1,
                "total_amount": 25.00,
                "realized_profit": None,
            },
        )

        response = self.client.get("/data")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Null Profit Purchase", body)
        self.assertIn('<td class="positive">$0.00</td>', body)

    def test_data_page_preserves_negative_realized_profit_display(self):
        self.client.post(
            "/api/transactions",
            json={
                "type": "sale",
                "name": "Loss Sale",
                "quantity": 1,
                "net_amount": 7.50,
                "realized_profit": -2.50,
            },
        )

        response = self.client.get("/data")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Loss Sale", body)
        self.assertIn('<td class="negative">$-2.50</td>', body)

    def test_card_detail_update_and_delete_routes(self):
        added = self.client.post(
            "/api/add-card", json={"game": "MTG", "card_line": "Lightning Bolt #150"}
        ).get_json()

        detail = self.client.get(f"/api/cards/{added['card_id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.get_json()["editable_name"], "Lightning Bolt #150")

        updated = self.client.patch(
            f"/api/cards/{added['card_id']}", json={"quantity": 2, "condition": "LP"}
        )
        self.assertEqual(updated.status_code, 200)
        new_id = updated.get_json()["card_id"]
        self.assertIn("2x Lightning Bolt #150 [LP]", (self.data_dir / "mtg_cards.txt").read_text())

        removed = self.client.delete(f"/api/cards/{new_id}")
        self.assertEqual(removed.status_code, 200)

    def test_wishlist_management_routes(self):
        added = self.client.post(
            "/api/wishlist",
            json={"game": "YGO", "card_line": "Dark Magician", "operator": "<", "target_price": 12},
        )
        self.assertEqual(added.status_code, 200)
        wishlist_id = added.get_json()["wishlist_id"]

        updated = self.client.patch(
            f"/api/wishlist/{wishlist_id}", json={"target_price": 10, "alert_enabled": False}
        )
        self.assertEqual(updated.status_code, 200)

        removed = self.client.delete(f"/api/wishlist/{updated.get_json()['wishlist_id']}")
        self.assertEqual(removed.status_code, 200)

    def test_csv_preview_and_backup_download(self):
        preview = self.client.post(
            "/api/import/preview",
            data={
                "file": (
                    io.BytesIO(b"Game,Card Name,Quantity\nMTG,Lightning Bolt,2\n"),
                    "cards.csv",
                )
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.get_json()["valid"], 1)

        self.client.post(
            "/api/add-card", json={"game": "MTG", "card_line": "Lightning Bolt"}
        )
        backup = self.client.get("/download/backup")
        self.assertEqual(backup.status_code, 200)
        self.assertEqual(backup.mimetype, "application/zip")


class AccessPinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "DATA_DIR": Path(self.tmp.name),
                "DISABLE_NETWORK": True,
                "ACCESS_PIN": "2468",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_pin_protects_mutations_and_private_downloads(self):
        locked = self.client.post(
            "/api/add-card", json={"game": "MTG", "card_line": "Lightning Bolt"}
        )
        self.assertEqual(locked.status_code, 401)
        self.assertEqual(self.client.get("/download/backup").status_code, 401)

        login = self.client.post("/login", data={"pin": "2468"})
        self.assertEqual(login.status_code, 302)
        with self.client.session_transaction() as session_data:
            csrf = session_data["csrf_token"]
        added = self.client.post(
            "/api/add-card",
            json={"game": "MTG", "card_line": "Lightning Bolt"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(added.status_code, 200)


if __name__ == "__main__":
    unittest.main()
