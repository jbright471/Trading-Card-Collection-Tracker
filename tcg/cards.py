"""Collection-list parsing & per-card processing."""
import time

from tcg.config import REQUEST_DELAY
from tcg_tracker.core import parse_collection_line
from tcg_tracker.pricing import fetch_entry


def dedupe_lines(lines):
    """In-memory dedupe preserving first occurrence; does not touch the source file."""
    seen = set()
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and stripped not in seen:
            seen.add(stripped)
            out.append(stripped)
    return out


def detect_game(line, default='MTG'):
    """Strip optional [MTG]/[YGO]/[PKM]/[CMC] prefix; return (game, remainder)."""
    upper = line.upper()
    for tag in ('MTG', 'YGO', 'PKM', 'CMC'):
        if upper.startswith(f'[{tag}]'):
            return tag, line[5:].strip()
    return default, line


def parse_card_line(card):
    """Parse '2x Card Name (Foil) #042 | 3.50' → (qty, clean_card_line, is_foil, buy_price)."""
    entry = _parse_scheduled_entry(card, "MTG")
    return entry.quantity, entry.name, entry.finish != "regular", entry.buy_price


def _parse_scheduled_entry(card, game):
    """Use the canonical parser while retaining legacy invalid-buy-price tolerance."""
    try:
        return parse_collection_line(card, game)
    except ValueError:
        card_text = str(card)
        if "|" not in card_text:
            raise
        return parse_collection_line(card_text.split("|", 1)[0], game)


def process_file(filename, default_game='MTG', last_run_prices=None, last_run_data=None):
    """Process a card list. Each line may be tagged [MTG]/[YGO]/[PKM]; default applies otherwise."""
    last_run_prices = last_run_prices or {}
    last_run_data = last_run_data or {}

    try:
        with open(filename, encoding='utf-8') as f:
            raw_lines = [
                line for line in f if line.strip() and not line.lstrip().startswith('#')
            ]
    except FileNotFoundError:
        print(f"Note: {filename} not found. Skipping.")
        return [], set()

    cards = dedupe_lines(raw_lines)
    results = []
    attempted_keys = set()
    print(f"Fetching prices for {len(cards)} card(s) from {filename}...")

    for raw_card in cards:
        game_name, card = detect_game(raw_card, default_game)
        entry = _parse_scheduled_entry(card, game_name)

        card_key = f"{game_name}|{card}"
        attempted_keys.add(card_key)

        try:
            data = fetch_entry(entry)
        except Exception as exc:
            data = None
            print(f"[{game_name}] Error fetching {entry.name}: {exc}")
        if data:
            unit_price_str = data['price']
            total_price_str = "N/A"
            profit_loss = data.get("profit_loss")
            trend_diff = None
            sort_val = -1.0

            if data.get("value") is not None or unit_price_str not in (None, "", 'N/A'):
                try:
                    total_price = data.get("value")
                    if total_price is None:
                        total_price = float(unit_price_str) * entry.quantity
                    total_price_str = f"{float(total_price):.2f}"
                    sort_val = float(total_price_str)

                    if card_key in last_run_prices:
                        try:
                            trend_diff = sort_val - float(last_run_prices[card_key])
                        except ValueError:
                            pass
                except ValueError:
                    pass

            results.append({
                'data': data,
                'quantity': entry.quantity,
                'price_str': total_price_str,
                'profit_loss': profit_loss,
                'sort_val': sort_val,
                'is_foil': entry.finish != "regular",
                'finish': entry.finish,
                'condition': entry.condition,
                'buy_price': entry.buy_price,
                'trend_diff': trend_diff,
                'card_key': card_key,
            })
            print(f"[{game_name}] Fetched: {data['name']} - ${total_price_str}")
        else:
            cached = _fallback_from_cache(card_key, entry, last_run_prices, last_run_data)
            if cached:
                results.append(cached)
                source = 'cached' if 'data' in cached and cached['data']['set'] != 'Cached' else 'cached price only'
                print(f"[{game_name}] Fetch failed ({source}): {cached['data']['name']} - ${cached['price_str']}")
            else:
                print(f"[{game_name}] Skipped (no cache): {card}")
        time.sleep(REQUEST_DELAY)
    return results, attempted_keys


def _fallback_from_cache(card_key, entry, last_run_prices, last_run_data):
    """Return a result dict reconstituted from previous-run cache, or None."""
    if card_key in last_run_data:
        cached = last_run_data[card_key]
        return {
            **cached,
            'quantity': entry.quantity,
            'is_foil': entry.finish != "regular",
            'finish': entry.finish,
            'condition': entry.condition,
            'buy_price': entry.buy_price,
            'trend_diff': None,
            'stale': True,
        }
    if card_key in last_run_prices:
        try:
            cached_price = float(last_run_prices[card_key])
        except ValueError:
            return None
        return {
            'data': {'game': entry.game, 'name': entry.name, 'set': 'Cached',
                     'price': last_run_prices[card_key], 'image': '', 'uri': '#'},
            'quantity': entry.quantity,
            'price_str': last_run_prices[card_key],
            'profit_loss': None,
            'sort_val': cached_price,
            'is_foil': entry.finish != "regular",
            'finish': entry.finish,
            'condition': entry.condition,
            'buy_price': entry.buy_price,
            'trend_diff': None,
            'card_key': card_key,
            'stale': True,
        }
    return None
