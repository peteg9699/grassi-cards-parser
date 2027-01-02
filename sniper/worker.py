import base64
import os
import re
import statistics
import time
from datetime import datetime, timedelta, timezone

import requests

from sniper.bid_engine import evaluate_max_bid
from sniper.llm_parser import (
    DEFAULT_GEMINI_MODEL,
    ParsedCard,
    normalize_card_key,
    parse_titles_in_batches,
)
from sniper.sheets_db import SniperSheetsDB

EBAY_OAUTH_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_BROWSE_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
COMPSNIPER_BASE = "https://api.compsniper.com"
SPORTS_SINGLES_CATEGORY_ID = "261328"

# Free pre-filter before spending LLM tokens
JUNK_TERMS = (
    "reprint", "rp ", "custom", "digital", "bunt", "lot of", "card lot",
    "break", "mystery", "pack", "box", "damaged", "cracked", "creased",
    "proxy", "aceo", "facsimile",
)

BASE_PARALLEL_EXCLUDES = (
    "refractor", "auto", "autograph", "mojo", "shimmer", "speckle", "raywave",
    "sapphire", "mega", "silver", "holo", "x-fractor", "xfractor", "atomic",
    "lava", "wave", "ice", "hyper", "scope", "disco", "mosaic", "gold", "blue",
    "green", "purple", "orange", "red", "pink", "black", "aqua", "yellow",
    "fuchsia", "platinum", "superfractor", "printing plate", "prism", "sepia",
    "negative", "variation", "image variation", "logofractor",
)

RAW_HYPE_PATTERNS = [
    r"psa\s*(?:10|9)\?",
    r"\bpsa\s*(?:ready|worthy|candidate)\b",
    r"\b(?:gradeable|looks\s*like\s*a?\s*psa|could\s*gem|gem\s*mint\?|ungraded|raw\s+card)\b",
]


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def env_int(name: str, default: int) -> int:
    try:
        return int(float(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


def extract_legacy_id(restful_item_id: str) -> str:
    parts = str(restful_item_id).split("|")
    return parts[1] if len(parts) >= 2 else str(restful_item_id)


def clean_float(val, default: float | None = None) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^0-9.-]", "", str(val))
    if not cleaned or cleaned in ("-", ".", "-."):
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def parse_iso_utc(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    s = str(date_str).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def format_time_left(end_utc_str: str) -> str:
    dt = parse_iso_utc(end_utc_str)
    if not dt:
        return "N/A"
    secs = (dt - datetime.now(timezone.utc)).total_seconds()
    if secs <= 0:
        return "Ended"
    hrs, mins = divmod(int(secs // 60), 60)
    return f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m"


def get_ebay_token(app_id: str, cert_id: str) -> str:
    creds = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
    resp = requests.post(
        EBAY_OAUTH_URL,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {creds}",
        },
        data={
            "grant_type": "client_credentials",
            "scope": "https://api.ebay.com/oauth/api_scope",
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_ending_auctions(
    token: str,
    query: str,
    hours_ahead: int = 24,
    min_bid: float = 5.0,
    max_bid: float = 160.0,
    zip_code: str = "33544",
    limit: int = 100,
    min_seller_fb_pct: float = 98.5,
) -> list[dict]:
    now = datetime.now(timezone.utc)
    end_cutoff = now + timedelta(hours=hours_ahead)
    date_window = f"[{now.strftime('%Y-%m-%dT%H:%M:%SZ')}..{end_cutoff.strftime('%Y-%m-%dT%H:%M:%SZ')}]"

    filters = [
        "buyingOptions:{AUCTION}",
        "deliveryCountry:US",
        f"itemEndDate:{date_window}",
        f"price:[{int(min_bid)}..{int(max_bid)}]",
        "priceCurrency:USD",
    ]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
        "X-EBAY-C-ENDUSERCTX": f"contextualLocation=country%3DUS%2Czip%3D{zip_code}",
    }
    params = {
        "q": query,
        "category_ids": SPORTS_SINGLES_CATEGORY_ID,
        "filter": ",".join(filters),
        "sort": "endingSoonest",
        "limit": limit,
    }
    resp = requests.get(EBAY_BROWSE_URL, headers=headers, params=params, timeout=20)
    resp.raise_for_status()
    items = resp.json().get("itemSummaries", [])

    cleaned: list[dict] = []
    for it in items:
        title = it.get("title", "")
        low_title = title.lower()
        if any(bad in low_title for bad in JUNK_TERMS):
            continue
        if any(re.search(pat, title, re.IGNORECASE) for pat in RAW_HYPE_PATTERNS):
            continue

        seller = it.get("seller", {})
        fb_pct = clean_float(seller.get("feedbackPercentage"), 0.0) or 0.0
        if fb_pct < min_seller_fb_pct:
            continue

        bid_obj = it.get("currentBidPrice") or it.get("price") or {}
        current_bid = clean_float(bid_obj.get("value"), 0.0) or 0.0

        ship_opts = it.get("shippingOptions", [])
        if ship_opts and "shippingCost" in ship_opts[0]:
            shipping = clean_float(ship_opts[0]["shippingCost"].get("value"), 6.0)
            shipping = 6.0 if shipping is None else shipping
        else:
            shipping = 6.0

        thumbs = it.get("thumbnailImages") or []
        img_url = thumbs[0].get("imageUrl", "") if thumbs else it.get("image", {}).get("imageUrl", "")

        cleaned.append({
            "item_id": extract_legacy_id(it.get("itemId", "")),
            "title": title,
            "current_bid": round(current_bid, 2),
            "shipping": round(shipping, 2),
            "bids": int(it.get("bidCount", 0) or 0),
            "end_utc": it.get("itemEndDate", ""),
            "seller": seller.get("username", ""),
            "url": it.get("itemWebUrl", ""),
            "image_url": img_url,
        })
    return cleaned


def fetch_compsniper_psa10_stats(api_key: str, card: ParsedCard) -> dict:
    """Calls CompSniper /v1/scrape (1 credit) and returns cleaned PSA 10 comp stats."""
    query = card.compsniper_query.strip()
    is_base = (card.parallel or "Base").strip().lower() in ("base", "")

    # Add negative tokens on Base cards to block refractors/color parallels
    if is_base and not card.is_autograph:
        protected = f"{card.brand_set or ''} {card.player or ''}".lower()
        neg = [f"-{w}" for w in BASE_PARALLEL_EXCLUDES if " " not in w and w not in protected]
        for tok in neg[:12]:
            if len(query) + len(tok) + 1 <= 290:
                query = f"{query} {tok}"

    resp = requests.get(
        f"{COMPSNIPER_BASE}/v1/scrape",
        headers={"Authorization": f"Bearer {api_key.strip()}"},
        params={
            "keyword": query,
            "ebaySite": "ebay.com",
            "count": "240",
            "bestOfferPrice": "true",
            "exactMatch": "true",
            "relevance": "true",
        },
        timeout=35,
    )
    resp.raise_for_status()
    raw_data = resp.json()
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []

    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)
    prices: list[float] = []
    sales_30d = 0

    card_num = (card.card_number or "").strip().lstrip("#")
    player_last = (card.player or "").strip().split()[-1].lower() if card.player else ""
    parallel_low = (card.parallel or "Base").strip().lower()

    for it in items:
        if str(it.get("matchQuality", "")).strip().lower() == "similar":
            continue
        title = str(it.get("title", ""))
        t_low = title.lower()

        if any(re.search(pat, title, re.IGNORECASE) for pat in RAW_HYPE_PATTERNS):
            continue
        if not re.search(r"\bpsa\s*10\b", title, re.IGNORECASE) or re.search(r"\bpsa\s*9\b", title, re.IGNORECASE):
            continue
        if player_last and player_last not in t_low:
            continue
        if card_num and not re.search(rf"(?<!/)(?:^|[\s#(-])#?\s*{re.escape(card_num)}\b", title, re.IGNORECASE):
            continue

        if is_base and not card.is_autograph:
            if re.search(r"(?:/|\bout of\s*)\d+", title, re.IGNORECASE):
                continue
            protected = f"{card.brand_set or ''} {card.player or ''}".lower()
            if any(re.search(rf"\b{re.escape(w)}\b", t_low) for w in BASE_PARALLEL_EXCLUDES if w not in protected):
                continue
        elif not is_base:
            # Ensure the first key word of the parallel appears in the comp title
            key_word = parallel_low.split()[0]
            if key_word and key_word not in t_low:
                continue

        status = str(it.get("acceptedOfferPriceStatus", "")).strip().lower()
        accepted = clean_float(it.get("acceptedOfferPrice"))
        sold = clean_float(it.get("soldPrice"))
        fallback = clean_float(it.get("price") or it.get("priceUsd") or it.get("amount"))

        if status == "found" and accepted and accepted > 0:
            price = accepted
        elif sold and sold > 0:
            price = sold
        elif fallback and fallback > 0:
            price = fallback
        else:
            continue

        prices.append(round(price, 2))
        sold_dt = parse_iso_utc(it.get("endedAt") or it.get("soldDate") or it.get("date"))
        if sold_dt and sold_dt >= cutoff_30d:
            sales_30d += 1

    # Outlier trim matching app.py (>1.65x or <0.45x median when 4+ comps)
    if len(prices) >= 4:
        med_init = statistics.median(prices)
        upper = max(med_init * 1.65, med_init + 10.0)
        lower = min(med_init * 0.45, max(0.0, med_init - 10.0))
        kept = [p for p in prices if lower <= p <= upper]
        if len(kept) >= 2:
            prices = kept

    # Cap to latest 10 comps so median reflects current market
    prices = prices[:10]
    if not prices:
        return {
            "card_key": normalize_card_key(card),
            "query_used": query,
            "comp_count": 0,
            "median": 0.0,
            "low": 0.0,
            "high": 0.0,
            "sales_30d": 0,
        }

    return {
        "card_key": normalize_card_key(card),
        "query_used": query,
        "comp_count": len(prices),
        "median": round(statistics.median(prices), 2),
        "low": round(min(prices), 2),
        "high": round(max(prices), 2),
        "sales_30d": sales_30d,
    }


def run_watchlist_lane(
    db: SniperSheetsDB,
    ebay_token: str,
    seen_ids: set[str],
    exit_channel: str,
    hours_ahead: int,
    target_margin: float,
    min_profit: float,
    zip_code: str,
) -> tuple[list[dict], list[dict]]:
    """Lane 1: Hunts active Watchlist cards at 0 CompSniper credits."""
    watchlist = [w for w in db.load_watchlist() if w.get("Active")]
    if not watchlist:
        print("[Lane 1 - Watchlist] No active cards in Watchlist tab. Skipping.")
        return [], []

    deals: list[dict] = []
    seen_log: list[dict] = []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"[Lane 1 - Watchlist] Scanning {len(watchlist)} active card(s)...")
    for w in watchlist:
        player = str(w.get("Player", "")).strip()
        card_set = str(w.get("Set", "")).strip()
        card_num = str(w.get("Card #", "")).strip().lstrip("#")
        p_mode = str(w.get("Parallel Mode", "Base Only")).strip()
        spec_par = str(w.get("Specific Parallel", "")).strip()
        cond = str(w.get("Hunt Condition", "Graded")).strip()
        grade = str(w.get("Hunt Grade", "")).strip()
        strategy = str(w.get("Strategy", "Flip Slab")).strip()
        est_exit = clean_float(w.get("Est. Exit ($)"), 0.0) or 0.0
        saved_max_buy = clean_float(w.get("Max Buy ($)"), 0.0) or 0.0
        min_prof_pct = (clean_float(w.get("Min Profit %"), target_margin * 100.0) or (target_margin * 100.0)) / 100.0

        is_raw = cond == "Raw (Ungraded)"
        q_parts = [p for p in [card_set, player, card_num, spec_par if p_mode == "Specific Parallel" else "", "" if is_raw else grade] if p]
        query = " ".join(q_parts)
        if not query:
            continue

        try:
            auctions = fetch_ending_auctions(
                ebay_token, query, hours_ahead=hours_ahead,
                min_bid=1.0, max_bid=max(saved_max_buy * 1.15, est_exit, 50.0),
                zip_code=zip_code, limit=40,
            )
        except Exception as err:
            print(f"  [Watchlist Error] {query}: {err}")
            continue

        card_label = f"{card_set} {player} #{card_num} {spec_par} {'Raw' if is_raw else grade}".strip()
        for auc in auctions:
            iid = auc["item_id"]
            if iid in seen_ids:
                continue
            seen_ids.add(iid)

            t_low = auc["title"].lower()
            if card_num and not re.search(rf"(?<!/)(?:^|[\s#(-])#?\s*{re.escape(card_num)}\b", auc["title"], re.IGNORECASE):
                seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "SKIP", "Note": "Card # mismatch"})
                continue
            if p_mode == "Base Only":
                protected = f"{card_set} {player}".lower()
                if any(re.search(rf"\b{re.escape(x)}\b", t_low) for x in BASE_PARALLEL_EXCLUDES if x not in protected):
                    seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "SKIP", "Note": "Parallel excluded"})
                    continue
            if not is_raw and grade:
                g_pat = r"\b" + r"\s*".join(re.escape(p) for p in grade.split()) + r"\b(?!\.\d)"
                if not re.search(g_pat, auc["title"], re.IGNORECASE):
                    seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "SKIP", "Note": "Grade mismatch"})
                    continue

            if strategy == "Buy Raw -> PSA" and saved_max_buy > 0:
                max_bid = round(saved_max_buy - auc["shipping"], 2)
                headroom = round(max_bid - auc["current_bid"], 2)
                if max_bid <= 2.0 or auc["current_bid"] >= max_bid:
                    seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "SKIP", "Note": "Bid >= saved max"})
                    continue
                est_prof, fee_val, used_exit = headroom, 0.0, est_exit
                used_channel = "raw_to_psa"
            else:
                ev = evaluate_max_bid(
                    median_comp=est_exit,
                    comp_count=10,
                    current_bid=auc["current_bid"],
                    inbound_shipping=auc["shipping"],
                    exit_channel=exit_channel if not is_raw else "ebay_store",
                    target_net_margin=min_prof_pct,
                    min_dollar_profit=min_profit,
                    min_comp_count=1,
                    min_exit_price=10.0,
                    max_exit_price=5000.0,
                    comp_haircut=1.0,
                )
                if not ev.actionable:
                    seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "SKIP", "Note": ev.skip_reason or ""})
                    continue
                max_bid, headroom, est_prof, fee_val, used_exit = (
                    ev.max_bid, ev.headroom, ev.projected_profit_at_max_bid, ev.selling_fee, ev.expected_exit_price
                )
                used_channel = ev.exit_channel

            grader_str = "RAW" if is_raw else (grade.split()[0] if grade else "PSA")
            grade_val = "" if is_raw else (grade.split()[-1] if len(grade.split()) > 1 else "")
            deals.append({
                "Status": "NEW",
                "Lane": "Watchlist",
                "Item ID": iid,
                "Title": auc["title"],
                "Parsed Card": card_label,
                "Grader": grader_str,
                "Grade": grade_val,
                "Confidence": 1.0,
                "Exit Channel": used_channel,
                "Comp Source": "Watchlist",
                "Comp Count": "WL",
                "Est. Exit ($)": used_exit,
                "Current Bid ($)": auc["current_bid"],
                "Inbound Ship ($)": auc["shipping"],
                "Max Bid ($)": max_bid,
                "Headroom ($)": headroom,
                "Est. Profit ($)": est_prof,
                "Fee ($)": fee_val,
                "Bids": auc["bids"],
                "Ends (UTC)": auc["end_utc"],
                "Time Left": format_time_left(auc["end_utc"]),
                "Seller": auc["seller"],
                "URL": auc["url"],
                "Image URL": auc["image_url"],
                "Found At (UTC)": now_iso,
            })
            seen_log.append({"Item ID": iid, "Lane": "Watchlist", "Outcome": "QUEUED", "Note": f"Max ${max_bid:.2f}"})

    return deals, seen_log


def run_discovery_lane(
    db: SniperSheetsDB,
    ebay_token: str,
    compsniper_key: str,
    gemini_key: str,
    seen_ids: set[str],
    queries: list[str],
    max_credits: int,
    exit_channel: str,
    hours_ahead: int,
    target_margin: float,
    min_profit: float,
    min_exit: float,
    max_exit: float,
    zip_code: str,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Lane 2: Broad PSA 10 auction discovery with Gemini parsing & Comp_Cache."""
    comp_cache = db.load_comp_cache(max_age_days=21)
    new_cache_entries: list[dict] = []
    deals: list[dict] = []
    seen_log: list[dict] = []

    candidates: list[dict] = []
    for q in queries:
        q = q.strip()
        if not q:
            continue
        print(f"[Lane 2 - Discovery] Searching eBay Browse API for: '{q}'...")
        try:
            auctions = fetch_ending_auctions(
                ebay_token, q, hours_ahead=hours_ahead,
                min_bid=5.0, max_bid=max_exit * 0.85,
                zip_code=zip_code, limit=100,
            )
        except Exception as err:
            print(f"  [Browse Error] '{q}': {err}")
            continue

        for auc in auctions:
            iid = auc["item_id"]
            if iid in seen_ids:
                continue
            seen_ids.add(iid)
            auc["source_query"] = q
            candidates.append(auc)

    print(f"[Lane 2 - Discovery] {len(candidates)} new unseen auctions to parse with Gemini.")
    if not candidates:
        return [], [], []

    # Cap LLM batch per run to 100 unseen listings to stay fast and cheap
    candidates = candidates[:100]
    parsed_map = parse_titles_in_batches(
        [{"item_id": c["item_id"], "title": c["title"]} for c in candidates],
        api_key=gemini_key,
        model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        batch_size=20,
    )

    credits_used = 0
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for auc in candidates:
        iid = auc["item_id"]
        card = parsed_map.get(iid)
        if not card:
            seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "SKIP", "Note": "No LLM output"})
            continue

        if not card.is_valid_single:
            seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "SKIP", "Note": card.rejection_reason or "Invalid single"})
            continue

        if card.grader != "PSA" or str(card.grade or "").strip() != "10":
            seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "SKIP", "Note": f"Not PSA 10 ({card.grader} {card.grade})"})
            continue

        if card.confidence < 0.85 or not card.player or not card.brand_set:
            seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "SKIP", "Note": f"Low conf ({card.confidence:.2f})"})
            continue

        card_key = normalize_card_key(card)
        comp_source = "Cache"
        comp_info = comp_cache.get(card_key)

        if comp_info is None:
            if credits_used >= max_credits:
                # Don't mark unseen cards as permanently skipped if we merely hit the credit cap
                continue
            try:
                comp_info = fetch_compsniper_psa10_stats(compsniper_key, card)
                credits_used += 1
                comp_source = "Live CS"
                comp_cache[card_key] = comp_info
                new_cache_entries.append(comp_info)
                print(f"  [CompSniper #{credits_used}/{max_credits}] {card_key} -> n={comp_info['comp_count']}, med=${comp_info['median']:.2f}")
                time.sleep(0.5)
            except Exception as err:
                print(f"  [CompSniper Error] {card_key}: {err}")
                continue

        ev = evaluate_max_bid(
            median_comp=comp_info["median"],
            comp_count=comp_info["comp_count"],
            current_bid=auc["current_bid"],
            inbound_shipping=auc["shipping"],
            exit_channel=exit_channel,
            target_net_margin=target_margin,
            min_dollar_profit=min_profit,
            min_comp_count=3,
            min_exit_price=min_exit,
            max_exit_price=max_exit,
            comp_haircut=0.95,
        )

        if not ev.actionable:
            seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "SKIP", "Note": ev.skip_reason or "Not actionable"})
            continue

        deals.append({
            "Status": "NEW",
            "Lane": "Discovery",
            "Item ID": iid,
            "Title": auc["title"],
            "Parsed Card": card.compsniper_query,
            "Grader": card.grader,
            "Grade": card.grade or "",
            "Confidence": round(card.confidence, 2),
            "Exit Channel": ev.exit_channel,
            "Comp Source": comp_source,
            "Comp Count": comp_info["comp_count"],
            "Est. Exit ($)": ev.expected_exit_price,
            "Current Bid ($)": auc["current_bid"],
            "Inbound Ship ($)": auc["shipping"],
            "Max Bid ($)": ev.max_bid,
            "Headroom ($)": ev.headroom,
            "Est. Profit ($)": ev.projected_profit_at_max_bid,
            "Fee ($)": ev.selling_fee,
            "Bids": auc["bids"],
            "Ends (UTC)": auc["end_utc"],
            "Time Left": format_time_left(auc["end_utc"]),
            "Seller": auc["seller"],
            "URL": auc["url"],
            "Image URL": auc["image_url"],
            "Found At (UTC)": now_iso,
        })
        seen_log.append({"Item ID": iid, "Lane": "Discovery", "Outcome": "QUEUED", "Note": f"Max ${ev.max_bid:.2f} ({comp_source})"})

    print(f"[Lane 2 - Discovery] Finished. Credits used: {credits_used}/{max_credits} | New deals queued: {len(deals)}")
    return deals, seen_log, new_cache_entries


def main():
    sheet_id = os.getenv("GSHEET_ID", "").strip()
    ebay_app_id = os.getenv("EBAY_APP_ID", "").strip()
    ebay_cert_id = os.getenv("EBAY_CERT_ID", "").strip()
    compsniper_key = os.getenv("COMPSNIPER_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    queries_raw = os.getenv("DISCOVERY_QUERIES", "PSA 10 Topps Chrome,PSA 10 Bowman Chrome")
    queries = [q.strip() for q in queries_raw.split(",") if q.strip()]
    max_credits = env_int("MAX_COMPSNIPER_CREDITS", 10)
    exit_channel = os.getenv("EXIT_CHANNEL", "psa_vault").strip()
    hours_ahead = env_int("AUCTION_HOURS", 24)
    target_margin = env_float("TARGET_MARGIN", 0.18)
    min_profit = env_float("MIN_PROFIT", 8.0)
    min_exit = env_float("MIN_EXIT", 35.0)
    max_exit = env_float("MAX_EXIT", 200.0)
    zip_code = os.getenv("ZIP_CODE", "33544").strip()

    print("=== Grassi Cards Auto-Sniper Worker Starting ===")
    db = SniperSheetsDB(sheet_id)
    seen_ids = db.load_seen_ids()
    print(f"Loaded {len(seen_ids)} previously seen eBay item IDs.")

    ebay_token = get_ebay_token(ebay_app_id, ebay_cert_id)

    wl_deals, wl_seen = run_watchlist_lane(
        db, ebay_token, seen_ids, exit_channel, hours_ahead, target_margin, min_profit, zip_code
    )
    disc_deals, disc_seen, new_cache = run_discovery_lane(
        db, ebay_token, compsniper_key, gemini_key, seen_ids, queries, max_credits,
        exit_channel, hours_ahead, target_margin, min_profit, min_exit, max_exit, zip_code
    )

    all_deals = wl_deals + disc_deals
    all_seen = wl_seen + disc_seen

    if new_cache:
        db.append_comp_cache_entries(new_cache)
    if all_deals:
        db.append_queue_deals(all_deals)
    if all_seen:
        db.append_seen_items(all_seen)

    print(
        f"=== Done! Watchlist deals: {len(wl_deals)} | Discovery deals: {len(disc_deals)} "
        f"| New comps cached: {len(new_cache)} | Seen logged: {len(all_seen)} ==="
    )


if __name__ == "__main__":
    main()
