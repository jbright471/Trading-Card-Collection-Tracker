"""Top-level orchestration — load caches, fetch, render, save."""
import json
import os
from datetime import datetime, timezone

from tcg.cards import process_file
from tcg.config import COLLECTION_FILE, DATA_DIR, LAST_RUN_DATA, LAST_RUN_PRICES
from tcg.history import (
    compute_daily_movers,
    compute_gainers_losers,
    compute_today_delta,
    load_card_history,
    load_value_history,
    save_card_history,
    update_history_and_graph,
)
from tcg.notify import send_deal_alert
from tcg.report import generate_html_report, write_excel
from tcg.wishlist import process_wishlist
from tcg_tracker.core import update_history
from tcg_tracker.storage import TrackerStore


def _load_json(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Error loading {path}: {e}")
        return {}


def _save_json(path, data, indent=4):
    try:
        with open(path, 'w') as f:
            json.dump(data, f, indent=indent)
        print(f"Updated {path}")
    except OSError as e:
        print(f"Error saving {path}: {e}")


def run():
    started_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    store = TrackerStore(DATA_DIR, collection_file=COLLECTION_FILE)
    with store.refresh_lock():
        _save_scheduled_status(
            store,
            state="running",
            phase="starting",
            current=0,
            total=0,
            message="Preparing scheduled refresh",
            started_at=started_at,
        )
        try:
            return _run_locked(store, started_at)
        except Exception as exc:
            previous = store.read_refresh_status()
            _save_scheduled_status(
                store,
                state="error",
                phase="error",
                current=previous.get("current", 0),
                total=previous.get("total", 0),
                message=str(exc),
                started_at=started_at,
                completed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
            )
            raise


def unit_prices(items):
    """Per-card prices for history, matching what the web refresh records for stacks."""
    return {
        item['card_key']: f"{item['sort_val'] / item['quantity']:.2f}"
        for item in items if item['price_str'] != 'N/A' and not item.get('stale')
    }


def _run_locked(store, started_at):
    # The web app only backs up when it starts, so take the day's backup here,
    # before this refresh rewrites the collection and history files.
    store.ensure_daily_backup()
    collection_count = len(store.read_entries())
    wishlist_count = store.count_wishlist_items()
    refresh_total = collection_count + wishlist_count
    _save_scheduled_status(
        store,
        state="running",
        phase="collection",
        current=0,
        total=refresh_total,
        message="Refreshing scheduled collection",
        started_at=started_at,
    )
    last_run_prices = _load_json(LAST_RUN_PRICES)
    last_run_data = _load_json(LAST_RUN_DATA)

    # Single collection file — lines may be tagged [MTG]/[YGO]/[PKM]; default is MTG.
    all_data, all_attempted_keys = process_file(
        COLLECTION_FILE, 'MTG', last_run_prices, last_run_data
    )

    total_collection_value = sum(item['sort_val'] for item in all_data if item['sort_val'] > 0)
    total_profit_loss = sum(item['profit_loss'] for item in all_data if item['profit_loss'] is not None)

    all_data.sort(key=lambda x: x['sort_val'], reverse=True)
    completed_collection = min(len(all_attempted_keys), collection_count)
    _save_scheduled_status(
        store,
        state="running",
        phase="collection",
        current=completed_collection,
        total=refresh_total,
        message="Scheduled collection refresh complete",
        started_at=started_at,
    )

    write_excel(all_data, total_collection_value, total_profit_loss)
    current_prices = {
        item['card_key']: item['price_str']
        for item in all_data if item['price_str'] != 'N/A' and not item.get('stale')
    }
    failed_keys = all_attempted_keys - set(current_prices)
    history_result = update_history(
        store.history_path,
        total_collection_value,
        failed_cards=len(failed_keys),
        total_cards=len(all_attempted_keys),
        max_failure_rate=0.0,
    )
    if history_result.updated:
        update_history_and_graph(total_collection_value)

    _save_scheduled_status(
        store,
        state="running",
        phase="wishlist",
        current=completed_collection,
        total=refresh_total,
        message="Refreshing scheduled wishlist",
        started_at=started_at,
    )
    deals = process_wishlist()
    send_deal_alert(deals)

    today = datetime.now().strftime('%Y-%m-%d')
    # Only count non-stale items as "current" prices so history reflects actual fetched data
    display_names = {item['card_key']: item['data']['name'] for item in all_data}
    save_card_history(today, unit_prices(all_data))
    card_history = load_card_history()
    movers_data = compute_daily_movers(card_history, display_names)
    value_history = load_value_history()
    dollar_delta, pct_delta = compute_today_delta(value_history)
    gainers, losers = compute_gainers_losers(card_history, all_data)

    generate_html_report(
        all_data, total_collection_value, total_profit_loss,
        value_history, movers_data, deals=deals,
        dollar_delta=dollar_delta, pct_delta=pct_delta,
        gainers=gainers, losers=losers,
    )

    # Persist caches — drop removed cards, keep last-known data for failed fetches
    merged_prices = {k: v for k, v in last_run_prices.items() if k in all_attempted_keys}
    merged_prices.update(current_prices)
    _save_json(LAST_RUN_PRICES, merged_prices)

    new_run_data = {
        item['card_key']: {
            'data': item['data'],
            'quantity': item['quantity'],
            'price_str': item['price_str'],
            'profit_loss': item['profit_loss'],
            'sort_val': item['sort_val'],
            'is_foil': item['is_foil'],
            'finish': item.get('finish'),
            'condition': item.get('condition'),
            'buy_price': item.get('buy_price'),
            'card_key': item['card_key'],
        }
        for item in all_data
        if not item.get('stale') and item['sort_val'] > 0
    }
    merged_run_data = {k: v for k, v in last_run_data.items() if k in all_attempted_keys}
    merged_run_data.update(new_run_data)
    _save_json(LAST_RUN_DATA, merged_run_data, indent=2)

    state = store.publish_scheduled_refresh(all_data)
    completed_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    _save_scheduled_status(
        store,
        state="complete",
        phase="complete",
        current=refresh_total,
        total=refresh_total,
        message="Scheduled refresh complete",
        started_at=started_at,
        completed_at=completed_at,
        result={
            'total_value': state['total_value'],
            'failures': len(state['failures']),
            'history_updated': history_result.updated,
            'history_note': history_result.reason,
            'wishlist_updated': store.count_wishlist_items(),
            'excel_available': store.excel_path.exists(),
        },
    )
    return state


def _save_scheduled_status(
    store,
    *,
    state,
    phase,
    current,
    total,
    message,
    started_at,
    completed_at=None,
    result=None,
):
    bounded_total = max(0, int(total or 0))
    bounded_current = min(max(0, int(current or 0)), bounded_total)
    status = {
        "state": state,
        "phase": phase,
        "current": bounded_current,
        "total": bounded_total,
        "message": str(message or "")[:500],
        "started_at": started_at,
        "completed_at": completed_at,
        "source": "scheduled",
    }
    if result is not None:
        status["result"] = result
    store.save_refresh_status(status)


if __name__ == '__main__':
    run()
