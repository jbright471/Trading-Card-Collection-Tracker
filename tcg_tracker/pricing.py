import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from email.utils import parsedate_to_datetime

from .core import (
    apply_valuation,
    card_identity,
    entry_fields,
    parse_collection_line,
    update_history,
)
from .storage import entry_to_card

USER_AGENT = "MultiTCGTracker/2.0"
DEFAULT_HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}
REQUEST_TIMEOUT_SECONDS = 15
REQUEST_DELAY_SECONDS = float(
    os.environ.get("REQUEST_DELAY", os.environ.get("TCG_TRACKER_REQUEST_DELAY_SECONDS", "0.75"))
)
HTTP_MAX_RETRIES = int(os.environ.get("HTTP_MAX_RETRIES", "4"))
HTTP_BACKOFF_SECONDS = float(os.environ.get("HTTP_BACKOFF_SECONDS", "1.0"))
HTTP_BACKOFF_MAX_SECONDS = float(os.environ.get("HTTP_BACKOFF_MAX_SECONDS", "20.0"))
SCRYFALL_MIN_INTERVAL_SECONDS = float(os.environ.get("SCRYFALL_MIN_INTERVAL_SECONDS", "0.65"))
_SCRYFALL_LOCK = threading.Lock()
_LAST_SCRYFALL_REQUEST_AT = 0.0
_MTG_PRINTING_VARIANT_RE = re.compile(
    r"\s*\((?:borderless|showcase|extended\s+art)\)",
    flags=re.IGNORECASE,
)
PRICECHARTING_COMICS = "https://www.pricecharting.com/game/comic-books-"
# A comic line ends with its PriceCharting page, `# <series>/<issue>`, since every variant has its own.
_COMIC_ID_RE = re.compile(r"\s*#\s*([^\s/#?]+/[^\s/#?]+)\s*$")
_COMIC_URL_RE = re.compile(
    r"^\s*(?:https?://)?(?:www\.)?pricecharting\.com/(?:[a-z]{2}/)?game/comic-books-([^\s/#?]+)/([^\s/#?]+)",
    flags=re.IGNORECASE,
)


def search_cards(game, query):
    game = str(game or "").upper()
    query = str(query or "").strip()
    if not query:
        return []
    if game == "MTG":
        return search_mtg(query)
    if game == "YGO":
        return search_ygo(query)
    if game == "PKM":
        return search_pokemon(query)
    if game == "CMC":
        return search_comics(query)
    raise ValueError(f"Unsupported game: {game}")


def refresh_collection(store, today=None, progress=None):
    refresh_day = today or date.today()
    entries = store.read_entries()
    previous_cards = store.load_state().get("cards", [])
    previous_by_id = {
        card.get("card_id"): card for card in previous_cards if card.get("card_id")
    }
    cards = []
    failures = []

    for index, entry in enumerate(entries):
        identity = card_identity(entry.game, entry.raw_line)
        try:
            card = fetch_entry(entry, today=refresh_day)
        except Exception as exc:
            previous = previous_by_id.get(identity)
            if not previous and index < len(previous_cards):
                candidate = previous_cards[index]
                if candidate.get("game") == entry.game:
                    previous = candidate
            fallback = dict(previous) if previous else entry_to_card(entry)
            fallback.update(
                {
                    **entry_fields(entry),
                    "stale": True,
                    "last_error": str(exc),
                }
            )
            apply_valuation(fallback)
            cards.append(fallback)
            failures.append({"card_id": identity, "game": entry.game, "name": entry.name, "error": str(exc)})
        else:
            cards.append(card)
        if progress:
            progress(index + 1, len(entries), f"Pricing {entry.name}")
        if index < len(entries) - 1:
            time.sleep(REQUEST_DELAY_SECONDS)

    total_value = sum(
        card.get("value") or 0
        for card in cards
        if str(card.get("currency") or "USD").upper() == "USD"
    )
    history_result = update_history(
        store.history_path,
        total_value,
        today=refresh_day,
        failed_cards=len(failures),
        total_cards=len(entries),
        max_failure_rate=0.0,
    )
    state = {
        "last_updated": refresh_day.isoformat(),
        "total_value": round(total_value, 2),
        "cards": cards,
        "failures": failures,
        "history_updated": history_result.updated,
        "history_note": history_result.reason,
    }
    store.save_state(state)
    store.save_card_history(cards, today=refresh_day)
    return state


def refresh_wishlist(store, today=None, progress=None):
    refresh_day = today or date.today()
    previous_items = store.read_wishlist(limit=0)
    cache_items = []
    failures = []

    for index, item in enumerate(previous_items):
        cached_item = dict(item)
        try:
            entry = parse_collection_line(item["card_line"], item["game"])
            card = fetch_entry(entry, today=refresh_day)
            current_price = price_to_float(
                card.get("unit_value")
                if card.get("unit_value") is not None
                else card.get("price")
            )
            cached_item.update(
                {
                    "name": card.get("name") or item["card_line"],
                    "set": card.get("set", ""),
                    "image": card.get("image", ""),
                    "uri": card.get("uri", "#"),
                    "current_price": current_price,
                    "source": card.get("source", ""),
                    "currency": card.get("currency", "USD"),
                    "price_as_of": card.get("price_as_of"),
                    "stale": False,
                    "is_deal": target_is_met(
                        current_price, item.get("operator"), item.get("target_price")
                    ),
                }
            )
        except Exception as exc:
            cached_item["stale"] = True
            cached_item["last_error"] = str(exc)
            failures.append(
                {
                    "wishlist_id": item.get("wishlist_id"),
                    "game": item["game"],
                    "name": item["card_line"],
                    "error": str(exc),
                }
            )

        cache_items.append(
            {
                "wishlist_id": cached_item.get("wishlist_id"),
                "game": cached_item["game"],
                "card_line": cached_item["card_line"],
                "name": cached_item.get("name") or cached_item["card_line"],
                "target_price": cached_item.get("target_price"),
                "target_label": cached_item.get("target") or "",
                "operator": cached_item.get("operator") or "<",
                "current_price": cached_item.get("current_price"),
                "set": cached_item.get("set", ""),
                "image": cached_item.get("image", ""),
                "uri": cached_item.get("uri", "#"),
                "source": cached_item.get("source", ""),
                "currency": cached_item.get("currency", "USD"),
                "price_as_of": cached_item.get("price_as_of"),
                "stale": bool(cached_item.get("stale")),
                "is_deal": bool(cached_item.get("is_deal")),
            }
        )
        if progress:
            progress(index + 1, len(previous_items), f"Checking {item['card_line']}")
        if index < len(previous_items) - 1:
            time.sleep(REQUEST_DELAY_SECONDS)

    if previous_items:
        store.save_wishlist_cache(cache_items, today=refresh_day)
    current_items = store.read_wishlist(limit=0)
    notifications = store.record_deal_notifications(previous_items, current_items)
    return {"items": current_items, "failures": failures, "notifications": notifications}


def target_is_met(price, operator, target):
    if price is None or target is None:
        return False
    if operator == "<=":
        return price <= target
    if operator == ">":
        return price > target
    if operator == ">=":
        return price >= target
    return price < target


def fetch_entry(entry, today=None):
    if entry.game == "MTG":
        result = fetch_mtg(entry.name, entry.finish)
    elif entry.game == "YGO":
        result = fetch_ygo(entry.name)
    elif entry.game == "PKM":
        result = fetch_pokemon(entry.name, entry.finish)
    elif entry.game == "CMC":
        result = fetch_comic(entry.name)
    else:
        raise ValueError(f"Unsupported game: {entry.game}")

    result.update(
        {
            **entry_fields(entry),
            "price_as_of": (today or date.today()).isoformat(),
            "stale": False,
            "last_error": "",
        }
    )
    if entry.slab and entry.slab.value is None:
        result.update(fetch_graded_price(result))
    return apply_valuation(result)


def fetch_graded_price(card, retries=None):
    """Look up what a Pokemon slab sells for in its exact company and grade on PriceCharting.

    Returns `graded_market` and `graded_uri`, with None and "" when the card or grade is not
    listed. Connection problems raise, so a refresh keeps the last-known price instead.
    Comics are handled by `comic_graded_price`.
    """
    if card.get("game") == "CMC":
        return comic_graded_price(card, retries=retries)
    missing = {"graded_market": None, "graded_uri": ""}
    number = str(card.get("source_line") or "").partition("#")[2].split(" ")
    number = next((part for part in number if part), "").rsplit("-", 1)[-1]
    number = re.sub(r"^0+(?=\d)", "", number)
    row = _graded_price_row(card.get("grader"), card.get("grade"))
    if card.get("game") != "PKM" or not (number and card.get("set") and card.get("name") and row):
        return missing

    # PriceCharting files gallery subsets under their parent set.
    card_set = re.sub(r" (?:Trainer|Galarian) Gallery$", "", card["set"])
    reverse = card.get("price_finish") == "reverseHolofoil"
    slug = _slug(f"{card['name']}{' reverse holo' if reverse else ''} {number}")
    uri = f"https://www.pricecharting.com/game/pokemon-{_slug(card_set)}/{slug}"
    page = request_text(urllib.parse.quote(uri, safe=":/&'"), accept="text/html", retries=retries)

    # Unknown cards return a search page, so confirm the exact number, set, and version.
    title = re.search(r"Full Price Guide:\s*(.*?)\s*#(\S+)\s*\(Pokemon (.*?)\)\s*</h2>", page, re.DOTALL)
    if not title:
        if "/search-products" in page or "Full Price Guide" not in page:
            return missing
        raise ValueError("Graded price page could not be read")
    name, listed_number, listed_set = (html.unescape(part) for part in title.groups())
    if (
        listed_number.lower() != number.lower()
        or _slug(listed_set) != _slug(card_set)
        or ("[" in name) != reverse
    ):
        return missing
    price = re.search(
        rf"<td>\s*{re.escape(row)}\s*</td>\s*<td[^>]*>\s*\$([\d,]+(?:\.\d+)?)\s*</td>", page
    )
    if not price:
        return missing
    return {"graded_market": float(price[1].replace(",", "")), "graded_uri": uri}


def _graded_price_row(grader, grade):
    """PriceCharting lists 10s by company but groups lower grades across companies."""
    number, _, special = str(grade or "").partition(" ")
    if not number:
        return ""
    if number == "10":
        return "" if grader == "GRADED" else {
            ("BGS", "BLACK"): "BGS 10 Black",
            ("CGC", "PRISTINE"): "CGC 10 Pristine",
        }.get((grader, special), "" if special else f"{grader} 10")
    return f"Grade {number if number == '9.5' else number.split('.')[0]}"


def _slug(value):
    return "-".join(re.sub(r"[^a-z0-9&' -]", "", str(value).lower()).replace("-", " ").split())


def comic_id(text):
    """`<series>/<issue>` from a PriceCharting comic link, or "" when the text is not one."""
    match = _COMIC_URL_RE.match(str(text or ""))
    return f"{match[1]}/{match[2]}".lower() if match else ""


def search_comics(query):
    """PriceCharting does not serve its search to the tracker, so comics are added by link."""
    identity = comic_id(query)
    if not identity:
        raise ValueError(
            "Paste a PriceCharting comic link, such as "
            f"{PRICECHARTING_COMICS}amazing-spider-man/amazing-spider-man-300-1988"
        )
    return [fetch_comic_by_id(identity)]


def fetch_comic(name, retries=None):
    match = _COMIC_ID_RE.search(str(name or ""))
    if not match:
        raise ValueError("Comic has no PriceCharting link; add it again from the Add page")
    return fetch_comic_by_id(match[1], retries=retries)


def fetch_comic_by_id(identity, retries=None):
    series, _, issue = identity.partition("/")
    uri = f"{PRICECHARTING_COMICS}{series}/{issue}"
    page = request_text(urllib.parse.quote(uri, safe=":/&'%"), accept="text/html", retries=retries)
    return comic_page_to_card(page, identity, uri)


def comic_page_to_card(page, identity, uri):
    heading = re.search(
        r'<h1[^>]*id="product_name"[^>]*>(.*?)<a[^>]*href="[^"]*/console/comic-books-([^"/?#]+)"[^>]*>(.*?)</a>',
        page,
        re.DOTALL,
    )
    if not heading:
        if "/search-products" in page or 'id="product_name"' not in page:
            raise ValueError(f"PriceCharting has no comic at {uri}")
        raise ValueError("Comic price page could not be read")
    if heading[2].lower() != identity.partition("/")[0]:
        raise ValueError(f"PriceCharting has no comic at {uri}")
    title = " ".join(html.unescape(re.sub(r"<[^>]+>", "", heading[1])).split())
    series = " ".join(html.unescape(re.sub(r"<[^>]+>", "", heading[3])).split())
    cover = re.search(r'<div class="cover">.*?<img[^>]*src=["\']([^"\']+)["\']', page, re.DOTALL)
    prices = comic_grade_prices(page)
    return {
        "game": "CMC",
        "name": title,
        "set": series,
        "price": prices.pop("Ungraded", None),
        "currency": "USD",
        "source": "PriceCharting",
        "image": cover[1] if cover and cover[1].startswith("https://") else "",
        "uri": uri,
        "card_line": f"{title} # {identity}",
        "finishes": ["regular"],
        "grade_prices": prices,
    }


def comic_grade_prices(page):
    """The Full Price Guide table: {"Ungraded": 377.02, "9.8": 3401.39, "10.0": ...}."""
    start = page.find('id="full-prices"')
    table = page[start : page.find("</table>", start)] if start >= 0 else ""
    prices = {}
    for label, amount in re.findall(
        r"<td>\s*([^<]+?)\s*</td>\s*<td[^>]*>\s*\$([\d,]+(?:\.\d+)?)\s*</td>", table
    ):
        try:
            label = f"{float(label):.1f}"
        except ValueError:
            pass
        prices[label] = float(amount.replace(",", ""))
    return prices


def comic_graded_price(card, retries=None):
    """Price a comic slab from PriceCharting's grade ladder.

    PriceCharting lists only some grades, so an unlisted one uses the next lower listed grade.
    Its prices are not split by label type, so a Signature, Qualified, or Restored slab gets the
    Universal price with a note saying so. Grades below the lowest listed one are not priced.
    """
    prices = card.get("grade_prices")
    uri = card.get("uri") or ""
    if not prices:
        fetched = fetch_comic(parse_collection_line(card.get("source_line") or "", "CMC").name, retries)
        prices, uri = fetched["grade_prices"], fetched["uri"]
    missing = {"graded_market": None, "graded_uri": "", "graded_note": ""}
    number, _, kind = str(card.get("grade") or "").partition(" ")
    try:
        wanted = float(number)
    except ValueError:
        return missing
    listed = sorted(
        (float(grade), grade) for grade in prices if grade.replace(".", "", 1).isdigit()
    )
    lower = [grade for value, grade in listed if value <= wanted]
    if not lower:
        return missing
    used = lower[-1]
    notes = []
    if float(used) != wanted:
        notes.append(f"Nearest listed grade: {used}")
    if kind:
        notes.append(f"Universal-label price; enter your own value for a {kind.title()} label")
    return {"graded_market": prices[used], "graded_uri": uri, "graded_note": " · ".join(notes)}


def search_mtg(query):
    url = "https://api.scryfall.com/cards/search?q=" + urllib.parse.quote(query)
    data = request_json(url)
    return [scryfall_to_card(card) for card in data.get("data", [])[:20]]


def fetch_mtg(name, finish="regular"):
    collector_match = re.search(r"\s*#\s*(\S+)\s*$", name)
    lookup_name = _mtg_lookup_name(re.sub(r"\s*#\s*\S+\s*$", "", name).strip())
    if collector_match:
        collector_number = _normalize_mtg_collector_number(collector_match.group(1))
        query = f'name:"{lookup_name}" cn:"{collector_number}"'
        matches = request_json(
            "https://api.scryfall.com/cards/search?q=" + urllib.parse.quote(query)
        ).get("data", [])
        if not matches:
            raise ValueError(f"MTG card not found for collector number {collector_number}")
        selected_printing = matches[0]
        returned_collector_number = _normalize_mtg_collector_number(
            selected_printing.get("collector_number")
        )
        if returned_collector_number != collector_number:
            raise ValueError(
                "MTG collector number mismatch: "
                f"requested {collector_number}, received {returned_collector_number or 'missing'}"
            )
        return scryfall_to_card(selected_printing, finish=finish)

    url = "https://api.scryfall.com/cards/named?fuzzy=" + urllib.parse.quote(lookup_name)
    return scryfall_to_card(request_json(url), finish=finish)


def _normalize_mtg_collector_number(value):
    collector_number = str(value or "")
    if collector_number.isdigit():
        return collector_number.lstrip("0") or "0"
    return collector_number


def _mtg_lookup_name(name):
    has_variant_annotation = _MTG_PRINTING_VARIANT_RE.search(name) is not None
    lookup_name = _MTG_PRINTING_VARIANT_RE.sub("", name)
    if has_variant_annotation and " - " in lookup_name:
        lookup_name = lookup_name.rsplit(" - ", 1)[1]
    return " ".join(lookup_name.split())


def scryfall_to_card(data, finish="regular"):
    prices = data.get("prices", {})
    key = {"regular": "usd", "foil": "usd_foil", "etched": "usd_etched"}.get(finish, "usd")
    price = prices.get(key)
    price_finish = finish
    if price is None:
        for fallback_key, fallback_finish in (("usd", "regular"), ("usd_foil", "foil"), ("usd_etched", "etched")):
            if prices.get(fallback_key) is not None:
                price = prices[fallback_key]
                price_finish = fallback_finish
                break
    image = ""
    if data.get("image_uris"):
        image = data["image_uris"].get("normal", "")
    elif data.get("card_faces"):
        image = data["card_faces"][0].get("image_uris", {}).get("normal", "")
    name = data.get("flavor_name") or data.get("name", "")
    collector_number = data.get("collector_number")
    return {
        "game": "MTG",
        "name": name,
        "set": data.get("set_name", ""),
        "set_code": data.get("set", ""),
        "price": price,
        "price_finish": price_finish,
        "currency": "USD",
        "source": "Scryfall",
        "image": image,
        "uri": data.get("scryfall_uri", "#"),
        "card_line": f"{name} # {collector_number}" if collector_number else name,
        "finishes": data.get("finishes", ["regular"]),
    }


def search_ygo(query):
    url = "https://db.ygoprodeck.com/api/v7/cardinfo.php?fname=" + urllib.parse.quote(query)
    data = request_json(url)
    return [ygo_to_card(card) for card in data.get("data", [])[:20]]


def fetch_ygo(name):
    set_match = re.search(r"\s*#\s*(\S+)\s*$", name)
    card_name = re.sub(r"\s*#\s*\S+\s*$", "", name).strip()
    url = "https://db.ygoprodeck.com/api/v7/cardinfo.php?name=" + urllib.parse.quote(card_name)
    cards = request_json(url).get("data", [])
    if not cards:
        raise ValueError(f"Yu-Gi-Oh! card not found: {card_name}")
    set_code = set_match.group(1) if set_match else None
    return ygo_to_card(cards[0], set_code=set_code)


def ygo_to_card(card, set_code=None):
    prices = card.get("card_prices") or [{}]
    images = card.get("card_images") or [{}]
    sets = card.get("card_sets") or [{}]
    selected_set = sets[0]
    if set_code:
        selected_set = next(
            (
                card_set
                for card_set in sets
                if str(card_set.get("set_code") or "").casefold() == set_code.casefold()
            ),
            None,
        )
        if selected_set is None:
            raise ValueError(f"Yu-Gi-Oh! card not found for set code {set_code}")
    name = card.get("name", "")
    return {
        "game": "YGO",
        "name": name,
        "set": selected_set.get("set_name", "Yu-Gi-Oh!"),
        "set_code": selected_set.get("set_code", ""),
        "price": selected_set.get("set_price") or prices[0].get("tcgplayer_price"),
        "currency": "USD",
        "source": "YGOPRODeck / TCGplayer",
        "image": images[0].get("image_url", ""),
        "uri": "https://db.ygoprodeck.com/card/?search=" + urllib.parse.quote(name),
        "card_line": f"{name} # {set_code}" if set_code else name,
        "finishes": ["regular", "foil"],
    }


def search_pokemon(query):
    url = "https://api.tcgdex.net/v2/en/cards?name=" + urllib.parse.quote(query)
    return [pokemon_to_card(card) for card in request_json(url)[:20]]


def fetch_pokemon(name, finish="regular"):
    card_id = name.rsplit("#", 1)[1].strip() if "#" in name else ""
    if card_id:
        url = "https://api.tcgdex.net/v2/en/cards/" + urllib.parse.quote(card_id, safe="-.")
        return pokemon_to_card(request_json(url), finish=finish)
    results = search_pokemon(name)
    if not results:
        raise ValueError(f"Pokemon card not found: {name}")
    first_card = results[0]
    if "#" not in first_card.get("card_line", ""):
        return first_card
    card_id = first_card["card_line"].rsplit("#", 1)[1].strip()
    url = "https://api.tcgdex.net/v2/en/cards/" + urllib.parse.quote(card_id, safe="-.")
    return pokemon_to_card(request_json(url), finish=finish)


def pokemon_to_card(card, finish="regular"):
    image = card.get("image", "")
    if image and not image.endswith("/high.png"):
        image = f"{image}/high.png"
    name = card.get("name", "")
    card_id = card.get("id", "")
    price, source, currency, variant = pokemon_price_detail(card, finish)
    return {
        "game": "PKM",
        "name": name,
        "set": card.get("set", {}).get("name", ""),
        "price": price,
        "price_finish": variant,
        "currency": currency,
        "source": source,
        "image": image,
        "uri": f"https://tcgdex.dev/en/cards/{card_id}" if card_id else "#",
        "card_line": f"{name} # {card_id}" if card_id else name,
        "finishes": ["regular", "foil"],
    }


def pokemon_price(card, finish="regular"):
    return pokemon_price_detail(card, finish)[0]


def pokemon_price_detail(card, finish="regular"):
    pricing = card.get("pricing") or {}
    tcgplayer = pricing.get("tcgplayer") or {}
    variants = (
        ("holofoil", "reverseHolofoil", "normal")
        if finish in {"foil", "etched"}
        else ("normal", "holofoil", "reverseHolofoil")
    )
    for variant in variants:
        values = tcgplayer.get(variant) or {}
        price = values.get("marketPrice") or values.get("market") or values.get("midPrice") or values.get("mid")
        if price is not None:
            return price, "TCGplayer via TCGdex", "USD", variant
    cardmarket = pricing.get("cardmarket") or {}
    price = cardmarket.get("avg") or cardmarket.get("trend")
    return price, "Cardmarket via TCGdex", "EUR", "market"


def request_json(url):
    return json.loads(request_text(url))


def request_text(url, accept="application/json", retries=None):
    retries = HTTP_MAX_RETRIES if retries is None else retries
    parsed_url = urllib.parse.urlparse(url)
    if parsed_url.scheme != "https" or not parsed_url.netloc:
        raise ValueError("Only HTTPS API URLs are allowed")
    last_error = None
    retryable = {408, 425, 429, 500, 502, 503, 504}
    for attempt in range(retries + 1):
        try:
            _pace_scryfall_request(url)
            request = urllib.request.Request(url, headers={**DEFAULT_HEADERS, "Accept": accept})
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # nosec B310
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in retryable or attempt >= retries:
                raise
            time.sleep(_retry_delay_seconds(exc, attempt))
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt >= retries:
                raise
            time.sleep(min(HTTP_BACKOFF_SECONDS * (2**attempt), HTTP_BACKOFF_MAX_SECONDS))
    raise last_error


def _pace_scryfall_request(url):
    if urllib.parse.urlparse(url).netloc.lower() != "api.scryfall.com":
        return
    global _LAST_SCRYFALL_REQUEST_AT
    with _SCRYFALL_LOCK:
        elapsed = time.monotonic() - _LAST_SCRYFALL_REQUEST_AT
        if elapsed < SCRYFALL_MIN_INTERVAL_SECONDS:
            time.sleep(SCRYFALL_MIN_INTERVAL_SECONDS - elapsed)
        _LAST_SCRYFALL_REQUEST_AT = time.monotonic()


def _retry_delay_seconds(error, attempt):
    retry_after = error.headers.get("Retry-After") if error.headers else None
    if retry_after:
        try:
            return min(float(retry_after), HTTP_BACKOFF_MAX_SECONDS)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                return min(max(retry_at.timestamp() - time.time(), 0), HTTP_BACKOFF_MAX_SECONDS)
            except (TypeError, ValueError):
                pass
    return min(HTTP_BACKOFF_SECONDS * (2**attempt), HTTP_BACKOFF_MAX_SECONDS)


def price_to_float(price):
    if price in (None, "", "N/A"):
        return None
    try:
        return float(price)
    except (TypeError, ValueError):
        return None
