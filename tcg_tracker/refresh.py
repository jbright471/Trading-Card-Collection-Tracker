import threading
from datetime import datetime, timezone

from .pricing import refresh_collection, refresh_wishlist


class RefreshManager:
    def __init__(self, store):
        self.store = store
        self._thread = None
        self._thread_lock = threading.Lock()
        self._lock_token = None

    def start(self):
        with self._thread_lock:
            current = self.store.read_refresh_status()
            lock_token = self.store.acquire_refresh_lock()
            if lock_token is None:
                return False, current
            self._lock_token = lock_token
            status = {
                "state": "queued",
                "phase": "starting",
                "current": 0,
                "total": 0,
                "message": "Preparing refresh",
                "started_at": _now(),
                "completed_at": None,
                "source": "web",
            }
            self.store.save_refresh_status(status)
            self._thread = threading.Thread(target=self._run, daemon=True, name="tcg-refresh")
            try:
                self._thread.start()
            except Exception:
                self.store.release_refresh_lock(self._lock_token)
                self._lock_token = None
                raise
            return True, status

    def _run(self):
        try:
            # Take the day's backup before this refresh rewrites any data files.
            self.store.ensure_daily_backup()
            entries = self.store.read_entries()
            wishlist = self.store.read_wishlist(limit=0)
            collection_total = len(entries)
            grand_total = collection_total + len(wishlist)
            self._status("running", "collection", 0, grand_total, "Refreshing collection")

            def collection_progress(current, total, message):
                self._status("running", "collection", current, grand_total, message)

            state = refresh_collection(self.store, progress=collection_progress)

            def wishlist_progress(current, total, message):
                self._status(
                    "running", "wishlist", collection_total + current, grand_total, message
                )

            wishlist_state = refresh_wishlist(self.store, progress=wishlist_progress)
            result = {
                "total_value": state.get("total_value"),
                "failures": len(state.get("failures", [])),
                "history_updated": state.get("history_updated"),
                "history_note": state.get("history_note"),
                "wishlist_updated": len(wishlist_state.get("items", [])),
                "wishlist_failures": len(wishlist_state.get("failures", [])),
                "notifications": len(wishlist_state.get("notifications", [])),
            }
            self.store.save_refresh_status(
                {
                    "state": "complete",
                    "phase": "complete",
                    "current": grand_total,
                    "total": grand_total,
                    "message": "Refresh complete",
                    "started_at": self.store.read_refresh_status().get("started_at"),
                    "completed_at": _now(),
                    "source": "web",
                    "result": result,
                }
            )
        except Exception as exc:
            self.store.save_refresh_status(
                {
                    "state": "error",
                    "phase": "error",
                    "current": self.store.read_refresh_status().get("current", 0),
                    "total": self.store.read_refresh_status().get("total", 0),
                    "message": str(exc)[:500],
                    "started_at": self.store.read_refresh_status().get("started_at"),
                    "completed_at": _now(),
                    "source": "web",
                }
            )
        finally:
            if self._lock_token is not None:
                self.store.release_refresh_lock(self._lock_token)
                self._lock_token = None

    def _status(self, state, phase, current, total, message):
        previous = self.store.read_refresh_status()
        bounded_total = max(0, int(total or 0))
        bounded_current = min(max(0, int(current or 0)), bounded_total)
        self.store.save_refresh_status(
            {
                "state": state,
                "phase": phase,
                "current": bounded_current,
                "total": bounded_total,
                "message": str(message or "")[:500],
                "started_at": previous.get("started_at") or _now(),
                "completed_at": None,
                "source": "web",
            }
        )


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
