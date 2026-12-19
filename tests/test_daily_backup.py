import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tcg import main
from tcg_tracker import refresh
from tcg_tracker.refresh import RefreshManager
from tcg_tracker.storage import TrackerStore

COLLECTION = "[MTG] Lightning Bolt #150 | 1.50\n"


class DailyBackupTests(unittest.TestCase):
    """The app runs for days without restarting, so refreshes take the daily backup."""

    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._directory.name)
        self.collection_path = self.data_dir / "my_cards.txt"
        self.collection_path.write_bytes(COLLECTION.encode("utf-8"))
        self.store = TrackerStore(self.data_dir, collection_file=self.collection_path)

    def tearDown(self):
        self._directory.cleanup()

    def daily_backups(self):
        return sorted(self.store.backups_path.glob("tcg-tracker-daily-*.zip"))

    def assert_backup_taken_before_refresh(self, observed):
        self.assertEqual(observed["count"], 1, "backup must exist before prices are fetched")
        with zipfile.ZipFile(self.daily_backups()[0]) as archive:
            self.assertEqual(archive.read("my_cards.txt").decode("utf-8"), COLLECTION)

    def test_scheduled_refresh_takes_the_daily_backup_first(self):
        observed = {}

        def stop_after_backup_check(*_args, **_kwargs):
            observed["count"] = len(self.daily_backups())
            raise RuntimeError("stop after the backup check")

        with (
            patch.object(main, "DATA_DIR", self.data_dir),
            patch.object(main, "COLLECTION_FILE", str(self.collection_path)),
            patch.object(main, "LAST_RUN_PRICES", str(self.data_dir / "last_run_prices.json")),
            patch.object(main, "LAST_RUN_DATA", str(self.data_dir / "last_run_data.json")),
            patch.object(main, "process_file", side_effect=stop_after_backup_check),
        ):
            with self.assertRaises(RuntimeError):
                main.run()

        self.assert_backup_taken_before_refresh(observed)

    def test_web_refresh_takes_the_daily_backup_first(self):
        observed = {}

        def stop_after_backup_check(*_args, **_kwargs):
            observed["count"] = len(self.daily_backups())
            raise RuntimeError("stop after the backup check")

        with patch.object(refresh, "refresh_collection", side_effect=stop_after_backup_check):
            RefreshManager(self.store)._run()

        self.assert_backup_taken_before_refresh(observed)
        self.assertEqual(self.store.read_refresh_status()["state"], "error")

    def test_refreshes_keep_one_daily_backup_per_day(self):
        with patch.object(refresh, "refresh_collection", side_effect=RuntimeError("offline")):
            manager = RefreshManager(self.store)
            manager._run()
            manager._run()

        self.assertEqual(len(self.daily_backups()), 1)


if __name__ == "__main__":
    unittest.main()
