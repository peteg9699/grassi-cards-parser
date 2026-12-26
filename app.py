import streamlit as st
import pandas as pd
import requests
import re
import uuid
import calendar
from datetime import datetime, date, timezone, timedelta
from urllib.parse import quote_plus

# --- Page Config ---
st.set_page_config(page_title="Grassi Cards: Deal Evaluator", layout="wide")
st.title("📈 Grassi Cards: Card Deal Evaluator")

COMPSNIPER_BASE = "https://api.compsniper.com"

DEFAULT_BASE_EXCLUDES = (
    "refractor, auto, autograph, mojo, shimmer, speckle, raywave, sapphire, mega, "
    "silver, holo, x-fractor, xfractor, atomic, lava, wave, ice, hyper, "
    "scope, disco, mosaic, checkerboard, tiger, zebra, lazer, pulsar, snakeskin, "
    "negative, variation, genesis, pandora, gold, blue, green, purple, "
    "orange, red, pink, black, aqua, yellow, fuchsia, platinum, superfractor, "
    "printing plate, numbered"
)

EXTRA_BASE_PARALLEL_PATTERNS = [
    r"\blaser\b",
    r"\brwb\b",
    r"red\s*[/\-]?\s*white\s*[/\-]?\s*blue",
    r"no\s*huddle",
    r"fast\s*break",
    r"cracked\s*ice",
    r"\bchoice\b",
    r"\breactive\b",
    r"\bparallel\b",
    r"\bsp\b",
    r"\bssp\b",
]

RAW_GRADING_EXCLUDES = [
    "psa", "bgs", "sgc", "cgc", "csg", "hga", "tag", "beckett", "graded", "slab", "slabbed"
]

RAW_HYPE_PATTERNS = [
    r"psa\s*(?:10|9)\?",
    r"\bpsa\s*(?:ready|worthy|candidate)\b",
    r"\b(?:gradeable|looks\s*like\s*a?\s*psa|could\s*gem|gem\s*mint\?|ungraded|raw\s+card)\b",
]

PANINI_BRAND_KEYWORDS = {
    "prizm", "mosaic", "optic", "select", "donruss", "contenders",
    "national treasures", "immaculate", "spectra", "chronicles",
    "flux", "obsidian", "certified", "absolute", "phoenix", "illusions"
}

TOPPS_BRAND_KEYWORDS = {
    "heritage", "stadium club", "finest", "allen & ginter",
    "inception", "tribute", "pristine", "cosmic chrome"
}

# Active PSA trading card grading tiers (psacard.com/services/tradingcardgrading, Dec 2026)
PSA_SERVICE_LEVELS = [
    {"name": "Bulk", "price": 31.99, "max_insured": 500, "min_days": 90, "max_days": 110,
     "note": "Collectors Club, 15-card min, 50/mo max"},
    {"name": "Value", "price": 39.99, "max_insured": 500, "min_days": 75, "max_days": 85,
     "note": "Single-card eligible"},
    {"name": "Standard", "price": 59.99, "max_insured": 1000, "min_days": 60, "max_days": 70,
     "note": "Single-card eligible"},
    {"name": "Priority", "price": 79.99, "max_insured": 1500, "min_days": 40, "max_days": 50,
     "note": "Formerly Regular"},
    {"name": "Express", "price": 199.00, "max_insured": 2500, "min_days": 20, "max_days": 30,
     "note": "Includes grader notes"},
    {"name": "Super Express", "price": 349.00, "max_insured": 5000, "min_days": 10, "max_days": 15,
     "note": "Premium imaging & grader notes"},
    {"name": "Premier", "price": 599.00, "max_insured": 10000, "min_days": 7, "max_days": 10,
     "note": "Formerly Walk-Through"},
    {"name": "Premium 1", "price": 999.00, "max_insured": 25000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
    {"name": "Premium 2", "price": 1999.00, "max_insured": 50000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
]
PSA_TIER_MAP = {t["name"]: t for t in PSA_SERVICE_LEVELS}
MAX_COMPS_PER_BUCKET = 10


def load_secret(key_name):
    """Safely reads from st.secrets without crashing if no secrets file exists."""
    try:
        return st.secrets.get(key_name, "")
    except Exception:
        return ""


# --- Initialize Session State ---
for state_key in (
    "tab1_data", "tab1_gem_data", "tab2_alt_data", "tab2_alt_search", "last_quota"
):
    if state_key not in st.session_state:
        st.session_state[state_key] = None


# --- Safe Parsing & Utility Helpers ---
def first_not_none(*values):
    for v in values:
        if v is not None:
            return v
    return None


def clean_float(val, default=None):
    if val is None or val == "" or isinstance(val, bool):
        return default
    if isinstance(val, dict):
        return clean_float(first_not_none(val.get("value"), val.get("amount")), default)
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = re.sub(r"[^0-9.-]", "", val)
        if not cleaned or cleaned in ("-", ".", "-."):
            return default
        try:
            return float(cleaned)
        except ValueError:
            return default
    return default


def parse_iso_date(date_str):
    if not date_str:
        return None
    s = str(date_str).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y"):
            try:
                return datetime.strptime(s[:12].strip(), fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None


def add_business_days(start_dt, business_days):
    cur = start_dt
    added = 0
    target = max(0, int(round(business_days)))
    while added < target:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur


def strip_gem_rate_keys(obj):
    """Ensures Tab 2 debug output never exposes gem rate keys."""
    if isinstance(obj, dict):
        return {
            k: strip_gem_rate_keys(v)
            for k, v in obj.items()
            if "gemrate" not in str(k).lower().replace("_", "")
        }
    if isinstance(obj, list):
        return [strip_gem_rate_keys(x) for x in obj]
    return obj


def format_http_error(resp):
    body = (resp.text or "").strip().replace("\n", " ")
    if len(body) > 300:
        body = body[:300] + "..."
    return f"HTTP {resp.status_code}: {body or resp.reason}"


def compsniper_get(api_key, path, params, timeout=30):
    url = f"{COMPSNIPER_BASE}{path}"
    headers = {"Authorization": f"Bearer {api_key.strip()}"}
    resp = requests.get(url, headers=headers, params=params, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"CompSniper {path} failed ({format_http_error(resp)})")
    quota = {
        "remaining": resp.headers.get("X-Usage-Remaining"),
        "rollover": resp.headers.get("X-Rollover-Balance"),
        "credits": resp.headers.get("X-Credit-Balance"),
    }
    return resp.json(), quota


def extract_comp_price(item):
    status = str(item.get("acceptedOfferPriceStatus", "")).strip().lower()
    accepted = clean_float(item.get("acceptedOfferPrice"))
    sold = clean_float(item.get("soldPrice"))
    fallback = clean_float(first_not_none(item.get("price"), item.get("priceUsd"), item.get("amount")))
    if status == "found" and accepted is not None and accepted > 0:
        return accepted, "Accepted BO"
    if accepted is not None and accepted > 0 and sold is None:
        return accepted, "Accepted BO"
    if sold is not None and sold > 0:
        return sold, "Sold Price"
    if fallback is not None and fallback > 0:
        return fallback, "Sold Price"
    return 0.0, "N/A"


# --- Fee, Postage & Profit Math ---
def calc_psa_return_ship_per_card(num_cards, est_card_val):
    """Estimates PSA domestic insured return postage per card (psacard.com/submissions/postage)."""
    n = max(1, int(num_cards))
    agg_val = n * max(0.0, float(est_card_val or 0.0))

    if agg_val <= 2000:
        b1, b5, b10, extra = 19.99, 24.99, 29.99, 0.39
    elif agg_val <= 12500:
        b1, b5, b10, extra = 34.99, 39.99, 44.99, 0.39
    elif agg_val <= 25000:
        b1, b5, b10, extra = 49.99, 54.99, 59.99, 0.39
    elif agg_val <= 50000:
        b1, b5, b10, extra = 59.99, 64.99, 69.99, 0.39
    else:
        b1, b5, b10, extra = 69.99, 74.99, 79.99, 0.69

    if n <= 4:
        total = b1
    elif n <= 9:
        total = b5
    elif n <= 19:
        total = b10
    else:
        total = b10 + ((n - 19) * extra)
    return round(total / n, 2), round(total, 2)


def calc_ebay_fees(sale_price, is_store=False, promoted_pct=3.5):
    """
    eBay Trading Card fees:
    - Standard: 13.25% up to $7,500 (2.35% above)
    - Store:    12.35% up to $2,500 (2.35% above)
    - Per-order: $0.30 (<= $10) / $0.40 (> $10)
    Assumes buyer-paid shipping covers outbound postage.
    """
    if sale_price is None or sale_price <= 0:
        return 0.0, 0.0, 0.0
    threshold = 2500.0 if is_store else 7500.0
    rate = 0.1235 if is_store else 0.1325
    fvf = (min(sale_price, threshold) * rate) + (max(0.0, sale_price - threshold) * 0.0235)
    per_order = 0.30 if sale_price <= 10.0 else 0.40
    promoted = sale_price * (promoted_pct / 100.0)
    return fvf, per_order, promoted


def calc_flip_metrics(buy_cost, exit_price, is_store=False, promoted_pct=3.5):
    if exit_price is None or exit_price <= 0:
        return None, None, 0.0
    fvf, per_order, promoted = calc_ebay_fees(exit_price, is_store=is_store, promoted_pct=promoted_pct)
    net_proceeds = exit_price - fvf - per_order - promoted
    net_profit = net_proceeds - buy_cost
    net_margin = (net_profit / exit_price) * 100.0
    return round(net_profit, 2), round(net_margin, 1), round(net_proceeds, 2)


def calc_max_buy_for_margin(exit_price, target_margin_pct, is_store=False, promoted_pct=3.5):
    if exit_price is None or exit_price <= 0:
        return 0.0
    _, _, net_proceeds = calc_flip_metrics(0.0, exit_price, is_store=is_store, promoted_pct=promoted_pct)
    return max(0.0, round(net_proceeds - (exit_price * (target_margin_pct / 100.0)), 2))


def calc_grading_economics(raw_buy, all_in_grade_cost, gem_rate_pct, psa10_exit, psa9_exit, is_store, promoted_pct, target_margin_pct):
    """
    Computes 2-outcome (PSA 10 / PSA 9) grading economics, exact break-even gem rate,
    and target-margin gem rate.
    """
    total_cost = raw_buy + all_in_grade_cost
    _, _, net10 = calc_flip_metrics(0.0, psa10_exit, is_store=is_store, promoted_pct=promoted_pct)
    _, _, net9 = calc_flip_metrics(0.0, psa9_exit, is_store=is_store, promoted_pct=promoted_pct)

    profit_if_10 = round(net10 - total_cost, 2)
    profit_if_9 = round(net9 - total_cost, 2)

    gr = max(0.0, min(1.0, gem_rate_pct / 100.0))
    ev_gross = (gr * psa10_exit) + ((1.0 - gr) * psa9_exit)
    ev_net_proceeds = (gr * net10) + ((1.0 - gr) * net9)
    ev_profit = round(ev_net_proceeds - total_cost, 2)
    ev_margin = round((ev_profit / ev_gross) * 100.0, 1) if ev_gross > 0 else 0.0

    if net9 >= total_cost:
        be_gem = 0.0
    elif net10 <= total_cost or net10 <= net9:
        be_gem = None
    else:
        be_gem = round(((total_cost - net9) / (net10 - net9)) * 100.0, 1)

    m = target_margin_pct / 100.0
    denom = (net10 - m * psa10_exit) - (net9 - m * psa9_exit)
    numer = total_cost - (net9 - m * psa9_exit)
    if numer <= 0:
        target_gem = 0.0
    elif denom <= 0:
        target_gem = None
    else:
        tg = (numer / denom) * 100.0
        target_gem = round(tg, 1) if tg <= 100.0 else None

    return {
        "total_cost": round(total_cost, 2),
        "net10": round(net10, 2),
        "net9": round(net9, 2),
        "profit_if_10": profit_if_10,
        "profit_if_9": profit_if_9,
        "ev_profit": ev_profit,
        "ev_margin": ev_margin,
        "be_gem": be_gem,
        "target_gem": target_gem,
    }


# --- Query & Title Filtering Helpers ---
def get_effective_excludes(exclude_csv, player="", card_set="", specific_parallel=""):
    if not exclude_csv.strip():
        return []
    protected_text = f"{player} {card_set} {specific_parallel}".lower()
    protected_words = set(re.findall(r"\b\w+\b", protected_text))
    effective = []
    for word in exclude_csv.split(","):
        w = word.strip()
        if not w:
            continue
        if w.lower() in protected_words or re.search(rf"\b{re.escape(w)}\b", protected_text, re.IGNORECASE):
            continue
        effective.append(w)
    return effective


def build_scrape_query(player, card_set, card_num, mode, specific_parallel, exclude_csv, force_grade=""):
    """Builds a CompSniper /v1/scrape query. Omit force_grade to pull Raw + PSA 10 + PSA 9 in 1 call."""
    parts = [player.strip()]
    if card_set.strip():
        parts.append(card_set.strip())
    if card_num.strip():
        parts.append(card_num.strip().lstrip("#").strip())
    if mode == "Specific Parallel" and specific_parallel.strip():
        parts.append(specific_parallel.strip())
    if force_grade and force_grade != "RAW_ONLY":
        parts.append(force_grade.strip())

    query = " ".join(parts)
    neg_tokens = []
    if force_grade == "RAW_ONLY":
        neg_tokens.extend([f"-{g}" for g in ["PSA", "BGS", "SGC", "CGC", "graded", "slab"]])

    if mode in ("Base Only", "Specific Parallel"):
        excludes = get_effective_excludes(exclude_csv, player, card_set, specific_parallel)
        neg_tokens.extend([f"-{w}" for w in excludes if " " not in w])

    for tok in neg_tokens[:20]:
        candidate = f"{query} {tok}".strip()
        if len(candidate) <= 300:
            query = candidate
        else:
            break
    return query


def _has_keyword(text, keywords):
    return any(re.search(rf"\b{re.escape(kw)}\b", text) for kw in keywords)


def _insert_brand(set_str, brand):
    if re.match(r"^\d{4}(?:-\d{2,4})?\s+", set_str):
        return re.sub(r"^(\d{4}(?:-\d{2,4})?)\s+", rf"\1 {brand} ", set_str, count=1)
    return f"{brand} {set_str}"


def build_default_psa_query(set_name, player_name, card_number, specific_parallel):
    s = set_name.strip()
    s_lower = s.lower()
    if not _has_keyword(s_lower, {"panini", "topps", "bowman"}):
        if _has_keyword(s_lower, PANINI_BRAND_KEYWORDS):
            s = _insert_brand(s, "Panini")
        elif _has_keyword(s_lower, TOPPS_BRAND_KEYWORDS):
            s = _insert_brand(s, "Topps")
    clean_num = card_number.strip().lstrip("#").strip() if card_number else ""
    return " ".join(p for p in [s, player_name.strip(), clean_num, specific_parallel.strip()] if p)


def matches_card_identity(
    title, mode, specific_parallel, exclude_csv, exclude_numbered,
    player="", card_set="", card_num="", subtitle=""
):
    """
    Enforces card number, parallel rules, Double-Prizm / Double-Mosaic / Select-Prizm catches,
    glued/misspelled Silver, subtitle checks, and excludes multi-card lots.
    """
    if not title:
        return False
    full_text = f"{title} {subtitle}".strip()

    if re.search(r"\b(lot\s+of\s+\d+|card\s+lot|\d+\s+card\s+lot|x\s*[2-9]|[2-9]\s*x\s+lot)\b", full_text, re.IGNORECASE):
        return False

    if card_num and card_num.strip():
        clean_num = card_num.strip().lstrip("#").strip()
        if not re.search(rf"(?<!/)(?:^|[\s#(-])#?\s*{re.escape(clean_num)}\b", title, re.IGNORECASE):
            return False

    if mode == "Specific Parallel" and specific_parallel.strip():
        if not re.search(rf"\b{re.escape(specific_parallel.strip())}\b", full_text, re.IGNORECASE):
            return False

    if mode in ("Base Only", "Specific Parallel"):
        protected_lower = f"{player} {card_set} {specific_parallel}".lower()

        if exclude_numbered and re.search(r"(?:/|\bout of\s*)\d+", full_text, re.IGNORECASE):
            return False
        for w in get_effective_excludes(exclude_csv, player, card_set, specific_parallel):
            if re.search(rf"\b{re.escape(w)}\b", full_text, re.IGNORECASE):
                return False

        if mode == "Base Only":
            # 1. Catch glued or misspelled Silver ("SilverPrizm", "Silvr", "Siver")
            if "silver" not in protected_lower and re.search(r"silver|silvr|siver", full_text, re.IGNORECASE):
                return False

            # 2. Catch common Panini/Topps parallel terms beyond DEFAULT_BASE_EXCLUDES
            for pat in EXTRA_BASE_PARALLEL_PATTERNS:
                if not re.search(pat, protected_lower, re.IGNORECASE) and re.search(pat, full_text, re.IGNORECASE):
                    return False

            # 3. Catch Panini "Double Prizm" Silver listings ("2020 Panini Prizm ... #307 Prizm")
            #    and standalone "Prizm" parallels on Select / Mosaic / Optic base searches
            set_prizm_cnt = len(re.findall(r"\bprizms?\b", card_set, re.IGNORECASE))
            is_panini_chrome = bool(re.search(r"\b(prizm|select|mosaic|optic)\b", card_set, re.IGNORECASE))
            if set_prizm_cnt > 0 or is_panini_chrome:
                cleaned_p = re.sub(r"\b(?:base\s+prizms?|prizms?\s+base)\b", "base", title, flags=re.IGNORECASE)
                if len(re.findall(r"\bprizms?\b", cleaned_p, re.IGNORECASE)) > set_prizm_cnt:
                    return False

            # 4. Catch Panini "Double Mosaic" Silver Mosaic listings
            set_mosaic_cnt = len(re.findall(r"\bmosaics?\b", card_set, re.IGNORECASE))
            if set_mosaic_cnt > 0:
                cleaned_m = re.sub(r"\b(?:base\s+mosaics?|mosaics?\s+base)\b", "base", title, flags=re.IGNORECASE)
                if len(re.findall(r"\bmosaics?\b", cleaned_m, re.IGNORECASE)) > set_mosaic_cnt:
                    return False
    return True


def classify_condition_bucket(title):
    """Classifies a listing title cleanly into 'PSA 10', 'PSA 9', 'RAW', or 'OTHER'."""
    if not title:
        return "OTHER"
    is_raw_hype = any(re.search(pat, title, re.IGNORECASE) for pat in RAW_HYPE_PATTERNS)

    if not is_raw_hype:
        if re.search(r"\bpsa\s*10\b", title, re.IGNORECASE) and not re.search(r"\bpsa\s*9\b", title, re.IGNORECASE):
            return "PSA 10"
        if re.search(r"\bpsa\s*9\b(?!\.\d)", title, re.IGNORECASE) and not re.search(r"\bpsa\s*10\b", title, re.IGNORECASE):
            return "PSA 9"

    if not any(re.search(rf"\b{re.escape(g)}\b", title, re.IGNORECASE) for g in RAW_GRADING_EXCLUDES):
        return "RAW"
    return "OTHER"


def filter_suspected_parallels(records, max_mult=1.65, min_mult=0.45, min_dollar_band=10.0):
    """
    Removes severe price outliers (such as unlabeled Silver Prizms with no parallel keyword)
    against the full bucket median before slicing the latest 10 comps.
    """
    if len(records) < 4:
        return records, 0
    med = float(pd.Series([r["Sold Price ($)"] for r in records]).median())
    if med <= 0:
        return records, 0
    upper_cap = max(med * max_mult, med + min_dollar_band)
    lower_cap = min(med * min_mult, max(0.0, med - min_dollar_band))
    kept = [r for r in records if lower_cap <= r["Sold Price ($)"] <= upper_cap]
    if len(kept) < 2:
        return records, 0
    return kept, len(records) - len(kept)


def tag_initial_outliers(records):
    """Pre-checks all records except the single lowest & highest when 3+ sales exist."""
    recs = [dict(r) for r in records[:MAX_COMPS_PER_BUCKET]]
    tagged = []
    if len(recs) >= 3:
        sorted_idx = sorted(range(len(recs)), key=lambda i: recs[i]["Total ($)"])
        low_i, high_i = sorted_idx[0], sorted_idx[-1]
        for i, r in enumerate(recs):
            if i == low_i:
                inc, note = False, "Auto-Drop: Low"
            elif i == high_i:
                inc, note = False, "Auto-Drop: High"
            else:
                inc, note = True, "Included"
            tagged.append({"Include": inc, "Trim Note": note, **r})
    else:
        for r in recs:
            tagged.append({"Include": True, "Trim Note": "Included (need 3+)", **r})
    return tagged


# --- CompSniper Cached API Calls ---
@st.cache_data(ttl=3600)
def fetch_scrape_240_cached(api_key, query, relevance_flag="false"):
    params = {
        "keyword": query,
        "ebaySite": "ebay.com",
        "count": "240",
        "bestOfferPrice": "true",
        "exactMatch": "true",
        "relevance": relevance_flag,
    }
    return compsniper_get(api_key, "/v1/scrape", params, timeout=30)


@st.cache_data(ttl=86400)
def fetch_psa_cert_cached(api_key, cert_num):
    return compsniper_get(api_key, "/v1/psa/cert", {"cert": cert_num.strip(), "count": "10"}, timeout=25)


@st.cache_data(ttl=3600)
def fetch_alt_search_cached(api_key, keyword):
    return compsniper_get(api_key, "/v1/alt/search", {"keyword": keyword.strip()}, timeout=25)


@st.cache_data(ttl=3600)
def fetch_alt_sales_cached(api_key, keyword="", asset_id="", grader="PSA", grade="10", count=1000):
    params = {"count": str(int(count)), "page": "1"}
    if asset_id and asset_id.strip():
        params["assetId"] = asset_id.strip()
    else:
        params["keyword"] = keyword.strip()
    if grader:
        params["grader"] = grader
    if grade:
        params["grade"] = str(grade)
    return compsniper_get(api_key, "/v1/alt/sales", params, timeout=60)


def parse_scrape_buckets(
    raw_data, fallback_raw_ship, fallback_slab_ship, mode, specific_parallel,
    exclude_csv, exclude_numbered, player, card_set, card_num
):
    """
    Splits a single count=240 /v1/scrape response locally into RAW, PSA 10, and PSA 9 lists,
    dropping loose 'similar' matches and suspected unlabeled parallel price outliers.
    """
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []
    buckets = {"RAW": [], "PSA 10": [], "PSA 9": []}

    for item in items:
        if str(item.get("matchQuality", "")).strip().lower() == "similar":
            continue

        title = item.get("title", "")
        subtitle = item.get("subtitle") or ""
        if not matches_card_identity(
            title, mode, specific_parallel, exclude_csv, exclude_numbered,
            player=player, card_set=card_set, card_num=card_num, subtitle=subtitle
        ):
            continue

        bucket = classify_condition_bucket(title)
        if bucket not in buckets:
            continue

        price, p_src = extract_comp_price(item)
        if price <= 0:
            continue

        default_ship = fallback_raw_ship if bucket == "RAW" else fallback_slab_ship
        raw_ship = item.get("shippingPrice") if item.get("shippingPrice") is not None else item.get("shipping")
        ship = clean_float(raw_ship, default=default_ship)

        sold_dt = parse_iso_date(item.get("endedAt") or item.get("soldDate") or item.get("date"))
        buckets[bucket].append({
            "Date": sold_dt.strftime("%Y-%m-%d") if sold_dt else "N/A",
            "Price Source": p_src,
            "Title": title,
            "Sold Price ($)": round(price, 2),
            "Shipping ($)": round(ship, 2),
            "Total ($)": round(price + ship, 2),
            "URL": item.get("url") or item.get("itemWebUrl") or None,
        })

    cleaned_buckets = {}
    outliers_removed = {}
    for k, v in buckets.items():
        filtered_v, dropped_cnt = filter_suspected_parallels(v)
        cleaned_buckets[k] = tag_initial_outliers(filtered_v)
        outliers_removed[k] = dropped_cnt

    return cleaned_buckets, len(items), outliers_removed


def parse_gem_rate_response(raw_data, source_kind="cert"):
    """Extracts matched description, gem rate, and pop counts from /v1/psa/cert."""
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}

    card_obj = payload.get("card") if isinstance(payload.get("card"), dict) else payload
    desc = str(first_not_none(card_obj.get("description"), payload.get("description"), "")).strip()
    if not desc:
        parts = [card_obj.get("year"), card_obj.get("setName") or card_obj.get("brand"),
                 card_obj.get("cardNumber"), card_obj.get("subject") or card_obj.get("player")]
        desc = " ".join(str(p).strip() for p in parts if p)

    pop_obj = payload.get("population") if isinstance(payload.get("population"), dict) else {}
    gem_rate = clean_float(first_not_none(pop_obj.get("gemRate"), payload.get("gemRate"), payload.get("psa10GemRate")))
    total_pop = clean_float(first_not_none(pop_obj.get("total"), pop_obj.get("totalGraded"), payload.get("totalPop"), payload.get("totalPopulation")))
    pop_10 = None

    grades_list = pop_obj.get("grades")
    if isinstance(grades_list, list):
        for entry in grades_list:
            if isinstance(entry, dict) and str(entry.get("grade", "")).lower().replace("psa", "").strip() == "10":
                pop_10 = clean_float(first_not_none(entry.get("count"), entry.get("pop"), entry.get("population"), entry.get("total")))
                break
    elif source_kind == "cert" and str(first_not_none(payload.get("grade"), card_obj.get("grade"), "")).strip() == "10":
        pop_10 = clean_float(first_not_none(pop_obj.get("atGrade"), payload.get("population")))

    if gem_rate is not None and 0 < gem_rate <= 1.0:
        gem_rate *= 100.0
    elif gem_rate is None and pop_10 is not None and total_pop is not None and total_pop > 0:
        gem_rate = (pop_10 / total_pop) * 100.0

    return {
        "description": desc,
        "gem_rate": round(gem_rate, 1) if gem_rate is not None else None,
        "pop_10": int(pop_10) if pop_10 is not None else None,
        "total_pop": int(total_pop) if total_pop is not None else None,
    }


# --- Alt Sales & 2-2-2 Price Channel Engine ---
def parse_alt_search_options(raw_search):
    payload = raw_search.get("data", raw_search) if isinstance(raw_search, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("cards") or payload.get("results") or payload.get("assets") or []
    opts = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            aid = str(first_not_none(it.get("assetId"), it.get("id"), "")).strip()
            if not aid:
                continue
            name = str(first_not_none(it.get("name"), it.get("title"), it.get("description"), aid)).strip()
            opts.append((aid, f"{name} (assetId: {aid[:8]}...)"))
    return opts


def parse_alt_sales_payload(raw_alt):
    """Parses /v1/alt/sales into a dated DataFrame, matched card label, and Alt Value metadata (no gem rate)."""
    payload = raw_alt.get("data", raw_alt) if isinstance(raw_alt, dict) else {}
    if not isinstance(payload, dict):
        payload = {}

    card_obj = payload.get("card") or payload.get("asset") or {}
    matched_card = ""
    if isinstance(card_obj, dict):
        matched_card = str(first_not_none(card_obj.get("name"), card_obj.get("title"), card_obj.get("description"), "")).strip()

    av = payload.get("altValue") or payload.get("valuation") or {}
    alt_val = clean_float(av.get("value") if isinstance(av, dict) else av)
    alt_low = clean_float(av.get("lowerBound") or av.get("low")) if isinstance(av, dict) else None
    alt_high = clean_float(av.get("upperBound") or av.get("high")) if isinstance(av, dict) else None
    alt_conf = first_not_none(av.get("confidence"), av.get("confidenceScore")) if isinstance(av, dict) else None

    sales_list = payload.get("items") or payload.get("sales") or payload.get("results") or []
    rows = []
    if isinstance(sales_list, list):
        for s in sales_list:
            if not isinstance(s, dict):
                continue
            price = clean_float(first_not_none(s.get("price"), s.get("priceUsd"), s.get("soldPrice"), s.get("amount")))
            dt = parse_iso_date(first_not_none(s.get("soldDate"), s.get("date"), s.get("saleDate"), s.get("endedAt"), s.get("timestamp")))
            if price is not None and price > 0 and dt is not None:
                rows.append({
                    "Date": dt.date(),
                    "Price ($)": round(price, 2),
                    "Venue": str(first_not_none(s.get("venue"), s.get("marketplace"), "Alt")).upper(),
                    "Sale Type": str(first_not_none(s.get("saleType"), s.get("type"), "")),
                    "URL": first_not_none(s.get("url"), s.get("listingUrl"), s.get("link")),
                })
    df = pd.DataFrame(rows).sort_values("Date") if rows else pd.DataFrame()
    return df, matched_card, {"value": alt_val, "low": alt_low, "high": alt_high, "confidence": alt_conf}


def detect_222_channel(df_2y, similarity_tol=0.18, min_days_apart=28):
    """
    Implements Hobby Card Life's 2-2-2 Rule over the last 2 years:
    Finds 2 similar local highs (Ceiling) and 2 similar local lows (Floor) using bi-weekly medians.
    """
    if df_2y is None or df_2y.empty:
        return None

    work = df_2y.copy().sort_values("Date")
    work["DateDT"] = pd.to_datetime(work["Date"])
    min_dt = work["DateDT"].min()
    work["Bucket"] = ((work["DateDT"] - min_dt).dt.days // 14)

    buckets = (
        work.groupby("Bucket", as_index=False)
        .agg(
            Date=("DateDT", lambda s: s.iloc[len(s) // 2]),
            MedianPrice=("Price ($)", "median"),
            Count=("Price ($)", "count"),
        )
        .sort_values("Date")
        .reset_index(drop=True)
    )

    prices = buckets["MedianPrice"].tolist()
    dates = buckets["Date"].tolist()
    n = len(prices)

    peaks = []
    valleys = []
    for i in range(n):
        left_p = prices[i - 1] if i > 0 else prices[i]
        right_p = prices[i + 1] if i < n - 1 else prices[i]
        if prices[i] >= left_p and prices[i] >= right_p and (i == 0 or i == n - 1 or prices[i] > left_p or prices[i] > right_p):
            peaks.append((prices[i], dates[i]))
        if prices[i] <= left_p and prices[i] <= right_p and (i == 0 or i == n - 1 or prices[i] < left_p or prices[i] < right_p):
            valleys.append((prices[i], dates[i]))

    peaks.sort(key=lambda x: x[0], reverse=True)
    distinct_peaks = []
    for p_val, p_dt in peaks:
        if all(abs((p_dt - d_dt).days) >= min_days_apart for _, d_dt in distinct_peaks):
            distinct_peaks.append((p_val, p_dt))

    valleys.sort(key=lambda x: x[0])
    distinct_valleys = []
    for v_val, v_dt in valleys:
        if all(abs((v_dt - d_dt).days) >= min_days_apart for _, d_dt in distinct_valleys):
            distinct_valleys.append((v_val, v_dt))

    ceiling_pair = None
    for i in range(min(len(distinct_peaks), 8)):
        for j in range(i + 1, min(len(distinct_peaks), 8)):
            p1, d1 = distinct_peaks[i]
            p2, d2 = distinct_peaks[j]
            if max(p1, p2) > 0 and abs(p1 - p2) / max(p1, p2) <= similarity_tol:
                ceiling_pair = ((round(p1, 2), d1.date()), (round(p2, 2), d2.date()))
                break
        if ceiling_pair:
            break

    floor_pair = None
    for i in range(min(len(distinct_valleys), 8)):
        for j in range(i + 1, min(len(distinct_valleys), 8)):
            v1, d1 = distinct_valleys[i]
            v2, d2 = distinct_valleys[j]
            if max(v1, v2) > 0 and abs(v1 - v2) / max(v1, v2) <= similarity_tol:
                floor_pair = ((round(v1, 2), d1.date()), (round(v2, 2), d2.date()))
                break
        if floor_pair:
            break

    p85 = round(float(work["Price ($)"].quantile(0.85)), 2)
    p15 = round(float(work["Price ($)"].quantile(0.15)), 2)

    if ceiling_pair:
        ceiling_val = round((ceiling_pair[0][0] + ceiling_pair[1][0]) / 2.0, 2)
        ceiling_note = (
            f"Matched 2 highs: ${ceiling_pair[0][0]:.2f} ({ceiling_pair[0][1]}) & "
            f"${ceiling_pair[1][0]:.2f} ({ceiling_pair[1][1]})"
        )
    else:
        ceiling_val = p85
        ceiling_note = "Estimated at 85th pct (no tight 2-high pair within 18%)"

    if floor_pair:
        floor_val = round((floor_pair[0][0] + floor_pair[1][0]) / 2.0, 2)
        floor_note = (
            f"Matched 2 lows: ${floor_pair[0][0]:.2f} ({floor_pair[0][1]}) & "
            f"${floor_pair[1][0]:.2f} ({floor_pair[1][1]})"
        )
    else:
        floor_val = p15
        floor_note = "Estimated at 15th pct (no tight 2-low pair within 18%)"

    if ceiling_val <= floor_val:
        floor_val, ceiling_val = p15, max(p85, round(p15 + 1.0, 2))
        floor_note = "Fallback 15th pct"
        ceiling_note = "Fallback 85th pct"

    return {
        "buckets": buckets,
        "floor": floor_val,
        "ceiling": ceiling_val,
        "floor_note": floor_note,
        "ceiling_note": ceiling_note,
        "floor_pair": floor_pair,
        "ceiling_pair": ceiling_pair,
    }


def compute_seasonality_and_momentum(df_all):
    """Computes Jan–Dec seasonality table, 3–6 month forward tilt, and 90-day momentum."""
    if df_all is None or df_all.empty:
        return None, None, None

    tmp = df_all.copy()
    tmp["DateDT"] = pd.to_datetime(tmp["Date"])
    tmp["Month"] = tmp["DateDT"].dt.month
    annual_med = float(tmp["Price ($)"].median())

    rows = []
    med_by_month = {}
    cnt_by_month = {}
    for m in range(1, 13):
        sub = tmp[tmp["Month"] == m]["Price ($)"]
        cnt = int(len(sub))
        cnt_by_month[m] = cnt
        if cnt > 0:
            med = round(float(sub.median()), 2)
            med_by_month[m] = med
            vs_ann = round(((med - annual_med) / annual_med) * 100.0, 1) if annual_med > 0 else 0.0
            rows.append({
                "Month #": m,
                "Month": calendar.month_abbr[m],
                "Median ($)": med,
                "vs Annual (%)": vs_ann,
                "Sales": cnt,
                "Sample": "⚠️ Low (<3)" if cnt < 3 else "✅ Good",
            })
        else:
            med_by_month[m] = None
            rows.append({
                "Month #": m,
                "Month": calendar.month_abbr[m],
                "Median ($)": None,
                "vs Annual (%)": None,
                "Sales": 0,
                "Sample": "— None",
            })

    today = date.today()
    cur_m = today.month
    cur_baseline = med_by_month.get(cur_m) or annual_med
    forward_months = [((cur_m - 1 + off) % 12) + 1 for off in (3, 4, 5, 6)]
    fwd_vals = [med_by_month[m] for m in forward_months if med_by_month.get(m) is not None]
    fwd_sales_total = sum(cnt_by_month[m] for m in forward_months)

    seasonal_change_pct = None
    best_fwd_month = None
    if fwd_vals and cur_baseline > 0:
        avg_fwd = sum(fwd_vals) / len(fwd_vals)
        seasonal_change_pct = round(((avg_fwd - cur_baseline) / cur_baseline) * 100.0, 1)
        best_m_num = max(
            [m for m in forward_months if med_by_month.get(m) is not None],
            key=lambda m: med_by_month[m]
        )
        best_fwd_month = f"{calendar.month_abbr[best_m_num]} (${med_by_month[best_m_num]:.2f}, n={cnt_by_month[best_m_num]})"

    cut_30 = pd.Timestamp(today - timedelta(days=30))
    cut_90 = pd.Timestamp(today - timedelta(days=90))
    recent_30 = tmp[tmp["DateDT"] >= cut_30]["Price ($)"]
    prior_60 = tmp[(tmp["DateDT"] < cut_30) & (tmp["DateDT"] >= cut_90)]["Price ($)"]
    momentum_pct = None
    if len(recent_30) >= 2 and len(prior_60) >= 2:
        p_med = float(prior_60.median())
        if p_med > 0:
            momentum_pct = round(((float(recent_30.median()) - p_med) / p_med) * 100.0, 1)

    return pd.DataFrame(rows), {
        "forward_labels": [calendar.month_abbr[m] for m in forward_months],
        "seasonal_change_pct": seasonal_change_pct,
        "best_fwd_month": best_fwd_month,
        "fwd_sales_total": fwd_sales_total,
        "cur_month_name": calendar.month_abbr[cur_m],
        "cur_month_n": cnt_by_month[cur_m],
    }, momentum_pct


# =====================================================================
# --- Sidebar: Credentials, Fees & Quota ---
# =====================================================================
with st.sidebar:
    st.header("🎯 CompSniper API")
    COMPSNIPER_API_KEY = st.text_input(
        "CompSniper API Key",
        value=load_secret("COMPSNIPER_API_KEY"),
        type="password",
        help="Starts with cs_live_. Stored securely in Streamlit Secrets."
    ).strip()

    q_info = st.session_state.get("last_quota")
    if q_info and any(q_info.values()):
        parts = []
        if q_info.get("remaining") is not None:
            parts.append(f"Monthly left: **{q_info['remaining']}**")
        if q_info.get("credits") is not None:
            parts.append(f"Credits: **{q_info['credits']}**")
        st.caption(" | ".join(parts))

    st.divider()
    st.header("💰 Fee & Profit Defaults")
    ebay_fee_tier = st.selectbox(
        "eBay Trading Card Fee Tier",
        ["Standard (13.25% up to $7,500)", "eBay Store (12.35% up to $2,500)"],
        index=0,
        help="2.35% above threshold; plus $0.30/order (<= $10) or $0.40/order (> $10)."
    )
    is_ebay_store = ebay_fee_tier.startswith("eBay Store")
    promoted_pct = st.slider(
        "Promoted Listings Ad Rate (%)", min_value=0.0, max_value=15.0, value=3.5, step=0.5,
        help="Buyer-paid shipping is assumed to cover outbound postage."
    )
    target_margin_pct = st.slider(
        "Target Net Profit Margin (%)", min_value=5, max_value=40, value=15, step=1,
        help="15% minimum (15%–20% typical flip target)."
    )

    st.divider()
    st.header("📦 Fallback Comp Shipping")
    fallback_slab_ship = st.number_input("Graded Slab Shipping ($)", value=6.00, step=0.50)
    fallback_raw_ship = st.number_input("Raw Card Shipping ($)", value=1.50, step=0.50)

# =====================================================================
# --- Top Shared Card Input Bar ---
# =====================================================================
c1, c2, c3, c4 = st.columns([2, 2, 1.2, 1.8])
with c1:
    player_name = st.text_input("Player Name", placeholder="e.g., Joe Burrow")
with c2:
    set_name = st.text_input("Set Name", placeholder="e.g., 2020 Prizm")
with c3:
    card_number = st.text_input("Card # (Optional)", placeholder="e.g., 307 or 99")
with c4:
    parallel_mode = st.selectbox("Parallel Filter", ["Base Only", "Specific Parallel", "All Parallels"], index=0)

specific_parallel = ""
if parallel_mode == "Specific Parallel":
    specific_parallel = st.text_input("Target Parallel Keyword", placeholder="e.g., Silver, Mojo, Blue Refractor")

if parallel_mode in ("Base Only", "Specific Parallel"):
    with st.expander("🛠️ Parallel Exclusion Keywords (Customize)", expanded=False):
        default_excl = DEFAULT_BASE_EXCLUDES if parallel_mode == "Base Only" else "auto, autograph, printing plate"
        exclude_keywords = st.text_area("Exclude words (comma-separated):", value=default_excl, height=68)
        exclude_numbered = st.checkbox("Exclude serial-numbered cards (e.g., /499, /99, /25)", value=True)
else:
    exclude_keywords = ""
    exclude_numbered = False

if player_name.strip() and set_name.strip():
    quick_ebay_q = " ".join(p for p in [set_name.strip(), player_name.strip(), card_number.strip().lstrip("#"), specific_parallel.strip()] if p)
    st.caption(
        f"🔗 Quick eBay Check (0 credits): "
        f"[Active BIN Listings](https://www.ebay.com/sch/i.html?_nkw={quote_plus(quick_ebay_q)}&LH_BIN=1&_sop=15) · "
        f"[Active Auctions](https://www.ebay.com/sch/i.html?_nkw={quote_plus(quick_ebay_q)}&LH_Auction=1&_sop=1)"
    )

# =====================================================================
# --- Main 2-Tab Evaluator ---
# =====================================================================
tab1, tab2 = st.tabs([
    "💎 Tab 1: Raw-to-PSA Grading Check",
    "📈 Tab 2: 2-Year Price Channel (2-2-2) & 3–6 Mo Flip Outlook"
])

# =====================================================================
# TAB 1: RAW-TO-PSA GRADING CHECK
# =====================================================================
with tab1:
    st.caption(
        "Pulls up to **240 recent eBay sales** in **1 CompSniper credit** (strict `exactMatch`, accepted Best Offers, "
        "Double-Prizm/Mosaic catches, and 1.65x price-outlier filtering) and splits them locally into **Raw**, **PSA 10**, and **PSA 9**."
    )

    if st.button("Pull Raw, PSA 10 & PSA 9 Sold Comps (1 Credit)", type="primary", key="btn_t1_pull"):
        if not COMPSNIPER_API_KEY:
            st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
        elif not player_name.strip() or not set_name.strip():
            st.warning("Enter both Player Name and Set Name above.")
        elif parallel_mode == "Specific Parallel" and not specific_parallel.strip():
            st.warning("Enter a Target Parallel Keyword (or switch to Base Only).")
        else:
            q_combined = build_scrape_query(
                player_name, set_name, card_number, parallel_mode, specific_parallel, exclude_keywords
            )
            try:
                with st.spinner("Pulling 240 recent sales & filtering Raw / PSA 10 / PSA 9..."):
                    raw_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_combined, relevance_flag="false")
                    st.session_state["last_quota"] = quota
                    buckets, raw_count, outliers_removed = parse_scrape_buckets(
                        raw_json, fallback_raw_ship, fallback_slab_ship,
                        parallel_mode, specific_parallel, exclude_keywords, exclude_numbered,
                        player_name, set_name, card_number
                    )
                    st.session_state["tab1_gem_data"] = None
                    st.session_state["tab1_data"] = {
                        "run_id": uuid.uuid4().hex[:8],
                        "query": q_combined,
                        "player": player_name.strip(),
                        "set_name": set_name.strip(),
                        "card_number": card_number.strip(),
                        "parallel_mode": parallel_mode,
                        "specific_parallel": specific_parallel.strip(),
                        "exclude_keywords": exclude_keywords,
                        "exclude_numbered": exclude_numbered,
                        "raw_scanned": raw_count,
                        "buckets": buckets,
                        "outliers_removed": outliers_removed,
                        "raw_json": raw_json,
                    }
            except Exception as e:
                st.error(str(e))

    t1 = st.session_state.get("tab1_data")
    if t1:
        out_map = t1.get("outliers_removed") or {}
        total_out_dropped = sum(out_map.values())
        outlier_note = f" | Auto-dropped **{total_out_dropped}** suspected unlabeled parallel outlier(s)" if total_out_dropped > 0 else ""
        st.caption(f"Scanned **{t1['raw_scanned']}** recent eBay sales{outlier_note} | Query: `{t1['query']}`")

        b_raw, b_10, b_9 = st.tabs([
            f"Raw Comps ({len(t1['buckets']['RAW'])})",
            f"PSA 10 Comps ({len(t1['buckets']['PSA 10'])})",
            f"PSA 9 Comps ({len(t1['buckets']['PSA 9'])})",
        ])

        def render_bucket_editor(tab_obj, bucket_key, fallback_grade_arg):
            with tab_obj:
                rows = t1["buckets"][bucket_key]
                dropped_here = out_map.get(bucket_key, 0)
                if dropped_here > 0:
                    st.caption(f"Filtered out **{dropped_here}** severe price outlier(s) (>1.65x or <0.45x bucket median) before taking the latest 10.")

                avg_tot, avg_item, kept_n = 0.0, 0.0, 0
                if rows:
                    df_b = pd.DataFrame(rows)[
                        ["Include", "Trim Note", "Date", "Price Source", "Title", "Sold Price ($)", "Shipping ($)", "Total ($)", "URL"]
                    ]
                    ed = st.data_editor(
                        df_b,
                        key=f"ed_{bucket_key}_{t1['run_id']}_{len(rows)}",
                        column_config={
                            "Include": st.column_config.CheckboxColumn("Use?", default=True),
                            "Sold Price ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "Shipping ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "Total ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "URL": st.column_config.LinkColumn("eBay", display_text="View"),
                        },
                        disabled=["Trim Note", "Date", "Price Source", "Title", "Sold Price ($)", "Shipping ($)", "Total ($)", "URL"],
                        hide_index=True,
                        use_container_width=True,
                    )
                    inc = ed[ed["Include"].fillna(False)]
                    kept_n = len(inc)
                    if kept_n > 0:
                        avg_tot = round(float(inc["Total ($)"].mean()), 2)
                        avg_item = round(float(inc["Sold Price ($)"].mean()), 2)
                else:
                    st.info(f"No {bucket_key} sales landed inside the 240-row combined scrape.")

                if len(rows) < 3:
                    if st.button(f"Fallback: Pull Dedicated {bucket_key} Comps (1 Credit)", key=f"fb_{bucket_key}_{t1['run_id']}"):
                        q_fb = build_scrape_query(
                            t1["player"], t1["set_name"], t1["card_number"],
                            t1["parallel_mode"], t1["specific_parallel"], t1["exclude_keywords"],
                            force_grade=fallback_grade_arg
                        )
                        try:
                            with st.spinner(f"Pulling dedicated {bucket_key} comps..."):
                                fb_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_fb, relevance_flag="true")
                                st.session_state["last_quota"] = quota
                                fb_buckets, _, fb_outliers = parse_scrape_buckets(
                                    fb_json, fallback_raw_ship, fallback_slab_ship,
                                    t1["parallel_mode"], t1["specific_parallel"],
                                    t1["exclude_keywords"], t1["exclude_numbered"],
                                    t1["player"], t1["set_name"], t1["card_number"]
                                )
                                t1["buckets"][bucket_key] = fb_buckets[bucket_key]
                                if "outliers_removed" not in t1 or t1["outliers_removed"] is None:
                                    t1["outliers_removed"] = {}
                                t1["outliers_removed"][bucket_key] = fb_outliers[bucket_key]
                                st.session_state["tab1_data"] = t1
                                st.rerun()
                        except Exception as e:
                            st.error(str(e))
                return avg_tot, avg_item, kept_n

        raw_avg_allin, raw_avg_item, raw_n = render_bucket_editor(b_raw, "RAW", "RAW_ONLY")
        p10_avg_allin, p10_avg_item, p10_n = render_bucket_editor(b_10, "PSA 10", "PSA 10")
        p9_avg_allin, p9_avg_item, p9_n = render_bucket_editor(b_9, "PSA 9", "PSA 9")

        # --- 0-Credit GemRate Quick Lookup + Optional 1-Credit Cert Lookup ---
        st.markdown("#### 🏆 Check Gem Rate (0 Credits via GemRate)")
        gemrate_query = build_default_psa_query(
            t1["set_name"], t1["player"], t1["card_number"], t1["specific_parallel"]
        )
        gr_col1, gr_col2 = st.columns([3, 1.5])
        with gr_col1:
            st.code(gemrate_query, language=None)
        with gr_col2:
            st.link_button(
                "🔎 Open GemRate Search",
                "https://www.gemrate.com/universal-search",
                use_container_width=True,
                help="Hover the left box to click Copy, open GemRate Universal Search, and paste."
            )

        with st.expander("Optional: Pull Official PSA Gem Rate by Cert # (1 Credit)", expanded=False):
            cert_for_gem = st.text_input(
                "Paste any PSA Cert # of this exact card",
                placeholder="e.g., 85123456",
                key=f"t1_cert_{t1['run_id']}"
            ).strip()
            if st.button("Pull Gem Rate by Cert # (1 Credit)", key="btn_t1_cert"):
                if not cert_for_gem:
                    st.warning("Enter a PSA Cert # first.")
                else:
                    try:
                        with st.spinner("Fetching /v1/psa/cert..."):
                            cj, quota = fetch_psa_cert_cached(COMPSNIPER_API_KEY, cert_for_gem)
                            st.session_state["last_quota"] = quota
                            parsed_gem = parse_gem_rate_response(cj, source_kind="cert")
                            last_nm = t1["player"].split()[-1].lower() if t1["player"] else ""
                            desc_low = (parsed_gem.get("description") or "").lower()
                            if last_nm and desc_low and last_nm not in desc_low:
                                st.warning(
                                    f"Cert mismatch: PSA returned '{parsed_gem['description']}', "
                                    f"which does not appear to match '{t1['player']}'. Gem Rate was not applied."
                                )
                            else:
                                st.session_state["tab1_gem_data"] = parsed_gem
                    except Exception as e:
                        st.error(str(e))

            gem_obj = st.session_state.get("tab1_gem_data")
            if gem_obj:
                gem_str = f"{gem_obj['gem_rate']:.1f}%" if gem_obj["gem_rate"] is not None else "N/A"
                pop10_str = f"{gem_obj['pop_10']:,}" if gem_obj["pop_10"] is not None else "N/A"
                tot_str = f"{gem_obj['total_pop']:,}" if gem_obj["total_pop"] is not None else "N/A"
                st.info(
                    f"**Matched PSA Card:** {gem_obj['description'] or 'Unknown'} | "
                    f"**Gem Rate:** {gem_str} | "
                    f"**PSA 10 Pop:** {pop10_str} / **Total:** {tot_str}"
                )

        # --- Grading Decision Inputs ---
        st.divider()
        st.subheader("🧮 PSA Grading Breakdown & Verdict")

        gem_obj = st.session_state.get("tab1_gem_data")
        default_gem = float(gem_obj["gem_rate"]) if (gem_obj and gem_obj.get("gem_rate") is not None) else 40.0

        in1, in2, in3, in4 = st.columns(4)
        with in1:
            raw_buy_cost = st.number_input(
                "Raw Buy Cost All-In ($)", value=float(raw_avg_allin), min_value=0.0, step=1.0,
                key=f"raw_in_{t1['run_id']}_{raw_avg_allin}",
                help="Pre-filled from trimmed Raw all-in comp. Adjust to the actual raw listing price you're eyeing."
            )
        with in2:
            psa10_exit = st.number_input(
                "Est. PSA 10 Resale ($)", value=float(p10_avg_item), min_value=0.0, step=5.0,
                key=f"p10_in_{t1['run_id']}_{p10_avg_item}",
                help="Pre-filled from trimmed PSA 10 item-only sold avg."
            )
        with in3:
            psa9_exit = st.number_input(
                "Est. PSA 9 Resale ($)", value=float(p9_avg_item), min_value=0.0, step=5.0,
                key=f"p9_in_{t1['run_id']}_{p9_avg_item}",
                help="Pre-filled from trimmed PSA 9 item-only sold avg."
            )
        with in4:
            est_gem_rate = st.number_input(
                "Est. Gem Rate (%)", value=min(100.0, max(0.0, default_gem)), min_value=0.0, max_value=100.0, step=1.0,
                key=f"gem_in_{t1['run_id']}_{default_gem}",
                help="Enter GemRate's PSA 10 % (subtract 5-15 pts for unseen online raw; cap at 65-75% for sharp in-hand copies)."
            )

        s1, s2, s3, s4 = st.columns([2, 1, 1, 1])
        with s1:
            selected_tier_name = st.selectbox(
                "Selected PSA Service Level",
                [f"{t['name']} (${t['price']:.2f} | max ${t['max_insured']:,} | {t['min_days']}–{t['max_days']} biz days)" for t in PSA_SERVICE_LEVELS],
                index=0,
                key=f"tier_sel_{t1['run_id']}"
            )
            tier_key = selected_tier_name.split(" (")[0]
            tier = PSA_TIER_MAP[tier_key]
        with s2:
            sub_size = st.number_input("Cards in Submission", min_value=1, max_value=100, value=15, step=1, key=f"subsz_{t1['run_id']}")
        with s3:
            inbound_ship = st.number_input("Inbound Ship / Card ($)", min_value=0.0, value=1.50, step=0.50, key=f"insh_{t1['run_id']}")
        with s4:
            ret_ship_card, ret_ship_tot = calc_psa_return_ship_per_card(sub_size, psa10_exit)
            st.metric("PSA Return Ship/Card", f"${ret_ship_card:.2f}", f"${ret_ship_tot:.2f} order")

        if psa10_exit > 0:
            all_in_grade = round(tier["price"] + ret_ship_card + inbound_ship, 2)
            econ = calc_grading_economics(
                raw_buy_cost, all_in_grade, est_gem_rate, psa10_exit, psa9_exit,
                is_ebay_store, promoted_pct, target_margin_pct
            )
            today_dt = date.today()
            est_back_min = add_business_days(today_dt, tier["min_days"] + 8)
            est_back_max = add_business_days(today_dt, tier["max_days"] + 8)

            warnings_list = []
            if psa10_exit > tier["max_insured"]:
                warnings_list.append(f"⚠️ **Upcharge Risk:** Est. PSA 10 (${psa10_exit:.2f}) exceeds {tier['name']}'s ${tier['max_insured']:,} max insured value.")
            if tier["name"] == "Bulk" and sub_size < 15:
                warnings_list.append("⚠️ **Bulk Minimum:** PSA Bulk requires 15+ cards (Collectors Club). Switch to **Value ($39.99)** for smaller orders.")
            for w_msg in warnings_list:
                st.warning(w_msg)

            be_gem_str = f"{econ['be_gem']:.1f}%" if econ["be_gem"] is not None else ">100% (impossible)"
            target_gem_note = (
                f" (Need {econ['target_gem']:.1f}% gem rate to hit {target_margin_pct}% margin)"
                if econ["target_gem"] is not None
                else ""
            )

            if econ["profit_if_10"] <= 0 or econ["ev_profit"] <= 0:
                reason_tail = (
                    "Even a PSA 10 loses money after fees."
                    if econ["profit_if_10"] <= 0
                    else f"Break-even requires a {be_gem_str} gem rate."
                )
                st.error(
                    f"🛑 **PASS — Do Not Grade at {tier['name']}** | "
                    f"All-in cost **${econ['total_cost']:.2f}** vs. EV Profit **${econ['ev_profit']:+.2f}** ({econ['ev_margin']:+.1f}% margin). "
                    f"{reason_tail}"
                )
            elif econ["ev_margin"] >= target_margin_pct:
                st.success(
                    f"✅ **GO — Worth Grading at {tier['name']}** | "
                    f"Est. EV Profit **${econ['ev_profit']:+.2f}** (**{econ['ev_margin']:.1f}%** margin, beats your {target_margin_pct}% target) | "
                    f"Break-Even Gem Rate: **{be_gem_str}** | Est. Back: **{est_back_min.strftime('%b %d')}–{est_back_max.strftime('%b %d, %Y')}**"
                )
            else:
                st.warning(
                    f"🟡 **BORDERLINE — Positive EV but Below {target_margin_pct}% Target** | "
                    f"Est. EV Profit **${econ['ev_profit']:+.2f}** ({econ['ev_margin']:.1f}% margin) | "
                    f"Break-Even Gem Rate: **{be_gem_str}**{target_gem_note}. "
                    f"Only proceed on an ultra-clean raw copy or buy raw lower."
                )

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("All-In Cost", f"${econ['total_cost']:.2f}", f"Raw ${raw_buy_cost:.2f} + Grade ${all_in_grade:.2f}")
            k2.metric("If PSA 10 (Net)", f"${econ['profit_if_10']:+.2f}", f"Net proceeds ${econ['net10']:.2f}")
            k3.metric("If PSA 9 (Net)", f"${econ['profit_if_9']:+.2f}", f"Net proceeds ${econ['net9']:.2f}")
            k4.metric("Expected Value (EV)", f"${econ['ev_profit']:+.2f}", f"{econ['ev_margin']:+.1f}% margin @ {est_gem_rate:.0f}% gem")
            k5.metric("Break-Even Gem Rate", be_gem_str, "Lower = safer cushion")

            fee_tier_lbl = "12.35% Store" if is_ebay_store else "13.25% Standard"
            st.caption(
                f"Simplified 2-outcome PSA 10 / PSA 9 model (a PSA 8 or lower reduces real EV). "
                f"eBay fees applied: {fee_tier_lbl} FVF + order fee + {promoted_pct:.1f}% Promoted Listings."
            )

            with st.expander("📊 Compare All PSA Service Levels Side-by-Side"):
                comp_rows = []
                for t in PSA_SERVICE_LEVELS[:7]:
                    g_cost = round(t["price"] + ret_ship_card + inbound_ship, 2)
                    e_t = calc_grading_economics(
                        raw_buy_cost, g_cost, est_gem_rate, psa10_exit, psa9_exit,
                        is_ebay_store, promoted_pct, target_margin_pct
                    )
                    b_min = add_business_days(today_dt, t["min_days"] + 8)
                    b_max = add_business_days(today_dt, t["max_days"] + 8)
                    flg = []
                    if psa10_exit > t["max_insured"]:
                        flg.append("⚠️ Upcharge")
                    if t["name"] == "Bulk" and sub_size < 15:
                        flg.append("⚠️ 15+ min")
                    comp_rows.append({
                        "PSA Tier": t["name"],
                        "Tier Fee ($)": t["price"],
                        "All-In Grade ($)": g_cost,
                        "Est. Back (+8d transit)": f"{b_min.strftime('%b %d')}–{b_max.strftime('%b %d')}",
                        "If PSA 10 ($)": e_t["profit_if_10"],
                        "If PSA 9 ($)": e_t["profit_if_9"],
                        "EV Profit ($)": e_t["ev_profit"],
                        "EV Margin (%)": e_t["ev_margin"],
                        "Break-Even Gem": f"{e_t['be_gem']:.1f}%" if e_t["be_gem"] is not None else ">100%",
                        "Notes": " | ".join(flg) if flg else t["note"],
                    })
                st.dataframe(
                    pd.DataFrame(comp_rows),
                    column_config={
                        "Tier Fee ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "All-In Grade ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "If PSA 10 ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "If PSA 9 ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "EV Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "EV Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    },
                    hide_index=True,
                    use_container_width=True,
                )
        else:
            st.info("Enter an **Est. PSA 10 Resale ($)** above (or use the fallback button in the PSA 10 Comps tab) to calculate the grading verdict.")


# =====================================================================
# TAB 2: 2-YEAR PRICE CHANNEL (2-2-2 RULE) & 3–6 MONTH FLIP OUTLOOK
# =====================================================================
with tab2:
    st.caption(
        "Pulls up to **1,000 multi-year sales** across eBay, Alt, Goldin, PWCC, Heritage & Fanatics Collect in **1 CompSniper credit** (`GET /v1/alt/sales`). "
        "Detects the **2-Year Price Channel (2 similar highs & 2 similar lows)** and scores the **3–6 month flip outlook**."
    )

    default_alt_kw = " ".join(
        p for p in [set_name.strip(), player_name.strip(), card_number.strip().lstrip("#"), specific_parallel.strip()] if p
    )

    a1, a2, a3 = st.columns([3, 1, 1])
    with a1:
        alt_keyword = st.text_input("Alt Card Search Keyword", value=default_alt_kw, placeholder="e.g., 2020 Panini Prizm Joe Burrow 307", key="t2_alt_kw")
    with a2:
        alt_grader = st.selectbox("Grader", ["PSA", "BGS", "SGC", "CGC", "raw"], index=0, key="t2_grader")
    with a3:
        alt_grade = st.text_input("Grade", value="" if alt_grader == "raw" else "10", key="t2_grade")

    chosen_asset_id = ""
    with st.expander("🔍 Optional: Verify Exact Alt Card / Parallel First (+1 Credit)", expanded=False):
        if st.button("Search Alt Card Catalog (1 Credit)", key="btn_alt_search"):
            if not COMPSNIPER_API_KEY:
                st.error("Add COMPSNIPER_API_KEY first.")
            elif not alt_keyword.strip():
                st.warning("Enter an Alt Card Search Keyword first.")
            else:
                try:
                    with st.spinner("Searching /v1/alt/search..."):
                        s_json, quota = fetch_alt_search_cached(COMPSNIPER_API_KEY, alt_keyword)
                        st.session_state["last_quota"] = quota
                        st.session_state["tab2_alt_search"] = s_json
                except Exception as e:
                    st.error(str(e))
        if st.session_state.get("tab2_alt_search") is not None:
            alt_opts = parse_alt_search_options(st.session_state["tab2_alt_search"])
            if alt_opts:
                lbl_map = {lbl: aid for aid, lbl in alt_opts}
                picked_lbl = st.selectbox("Select Exact Alt Card:", ["(Use Keyword Auto-Match)"] + list(lbl_map.keys()), key="t2_alt_pick")
                if picked_lbl != "(Use Keyword Auto-Match)":
                    chosen_asset_id = lbl_map[picked_lbl]
            else:
                st.info("No Alt catalog entries returned for that keyword.")

    if st.button("Analyze 2-Year Price Channel & 3–6 Mo Outlook (1 Credit)", type="primary", key="btn_t2_run"):
        if not COMPSNIPER_API_KEY:
            st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
        elif not alt_keyword.strip() and not chosen_asset_id:
            st.warning("Enter an Alt Card Search Keyword above.")
        else:
            try:
                with st.spinner("Fetching up to 1,000 multi-year sales from /v1/alt/sales (~15s on first lookup)..."):
                    alt_json, quota = fetch_alt_sales_cached(
                        COMPSNIPER_API_KEY,
                        keyword=alt_keyword,
                        asset_id=chosen_asset_id,
                        grader="" if alt_grader == "raw" else alt_grader,
                        grade="" if alt_grader == "raw" else alt_grade.strip(),
                        count=1000,
                    )
                    st.session_state["last_quota"] = quota
                    df_all, matched_name, av_meta = parse_alt_sales_payload(alt_json)
                    st.session_state["tab2_alt_data"] = {
                        "run_id": uuid.uuid4().hex[:8],
                        "keyword": alt_keyword.strip(),
                        "grader": alt_grader,
                        "grade": alt_grade.strip(),
                        "matched_name": matched_name,
                        "av_meta": av_meta,
                        "df_all": df_all,
                        "raw_json": alt_json,
                    }
            except Exception as e:
                st.error(str(e))

    t2 = st.session_state.get("tab2_alt_data")
    if t2:
        df_all = t2["df_all"]
        av_meta = t2["av_meta"]
        label_grade = "Raw" if t2["grader"] == "raw" else f"{t2['grader']} {t2['grade']}".strip()

        if t2["matched_name"]:
            st.info(f"**Matched Alt Card:** {t2['matched_name']} — **{label_grade}** ({len(df_all)} total sales loaded)")
        else:
            st.caption(f"Loaded **{len(df_all)}** multi-year sales for `{t2['keyword']}` ({label_grade}).")

        if df_all.empty:
            st.warning("No dated sales returned. Try shortening the Alt Keyword (e.g., drop '#' or extra words) or use the optional Alt Card Catalog search above.")
        else:
            cutoff_2y = date.today() - timedelta(days=730)
            df_2y = df_all[df_all["Date"] >= cutoff_2y].copy()
            if df_2y.empty:
                st.warning("No sales found in the last 24 months; displaying full available history instead.")
                df_2y = df_all.copy()

            chan = detect_222_channel(df_2y)

            recent_5_med = round(float(df_2y.tail(min(5, len(df_2y)))["Price ($)"].median()), 2)
            default_cur_price = round(float(av_meta["value"]), 2) if (av_meta.get("value") and av_meta["value"] > 0) else recent_5_med
            alt_val_help = f" | Alt Value: ${av_meta['value']:.2f}" if av_meta.get("value") else ""

            # --- Section 1: 2-2-2 Price Channel Controls & Chart ---
            st.subheader("📏 2-Year Price Channel (2-2-2 Rule)")
            st.caption(f"**Auto-Detected Floor:** {chan['floor_note']}  \n**Auto-Detected Ceiling:** {chan['ceiling_note']}")

            ov1, ov2, ov3 = st.columns(3)
            with ov1:
                cur_price = st.number_input(
                    "Current Market / Buy Price ($)", value=float(default_cur_price), min_value=0.0, step=5.0,
                    key=f"t2_cur_{t2['run_id']}_{default_cur_price}",
                    help=f"Recent 5-sale median: ${recent_5_med:.2f}{alt_val_help}"
                )
            with ov2:
                floor_val = st.number_input(
                    "Channel Floor ($) — Editable", value=float(chan["floor"]), min_value=0.0, step=5.0,
                    key=f"t2_flr_{t2['run_id']}_{chan['floor']}"
                )
            with ov3:
                ceiling_val = st.number_input(
                    "Channel Ceiling ($) — Editable", value=float(chan["ceiling"]), min_value=0.0, step=5.0,
                    key=f"t2_ceil_{t2['run_id']}_{chan['ceiling']}"
                )

            chart_df = chan["buckets"][["Date", "MedianPrice"]].copy().rename(columns={"MedianPrice": "Bi-Weekly Median ($)"})
            chart_df["Channel Floor ($)"] = floor_val
            chart_df["Channel Ceiling ($)"] = ceiling_val
            chart_df = chart_df.set_index("Date")
            st.line_chart(chart_df)

            ch_span = max(0.01, ceiling_val - floor_val)
            ch_pos_pct = round(((cur_price - floor_val) / ch_span) * 100.0, 1)

            prof_now, marg_now, _ = calc_flip_metrics(cur_price, ceiling_val, is_store=is_ebay_store, promoted_pct=promoted_pct)
            prof_flr, marg_flr, _ = calc_flip_metrics(floor_val, ceiling_val, is_store=is_ebay_store, promoted_pct=promoted_pct)
            max_buy_for_ceil = calc_max_buy_for_margin(ceiling_val, target_margin_pct, is_store=is_ebay_store, promoted_pct=promoted_pct)

            cm1, cm2, cm3, cm4, cm5 = st.columns(5)
            pos_label = "Below Floor" if ch_pos_pct < 0 else ("Bottom Third" if ch_pos_pct <= 33 else ("Mid-Channel" if ch_pos_pct <= 67 else "Upper Third / Near Ceiling"))
            cm1.metric("Channel Position", f"{ch_pos_pct:.0f}%", pos_label)
            cm2.metric("Flip Now → Ceiling", f"${prof_now:+.2f}" if prof_now is not None else "N/A",
                       f"{marg_now:+.1f}% net margin" if marg_now is not None else None)
            cm3.metric("Floor → Ceiling Profit", f"${prof_flr:+.2f}" if prof_flr is not None else "N/A",
                       f"{marg_flr:+.1f}% max margin" if marg_flr is not None else None)
            cm4.metric(f"Max Buy ({target_margin_pct}% Margin)", f"${max_buy_for_ceil:.2f}", "Targeting Ceiling exit")
            cm5_sub = f"Alt Value: ${av_meta['value']:.2f}" if av_meta.get("value") else f"Last 5 med: ${recent_5_med:.2f}"
            cm5.metric("2-Year Sales Analyzed", f"{len(df_2y)}", cm5_sub)

            # --- Section 2: 3–6 Month Directional Trend & Flip Candidate Signal ---
            st.divider()
            st.subheader("🧭 3–6 Month Price Trend & Flip Candidate Outlook")

            seas_scope = st.radio(
                "Seasonality Sample Window",
                ["All Available Years (More seasonal cycles)", "Last 2 Years Only (Matches channel window)"],
                horizontal=True, key=f"t2_ssc_{t2['run_id']}"
            )
            df_for_seas = df_all if seas_scope.startswith("All") else df_2y
            seas_df, fwd_info, mom_90d = compute_seasonality_and_momentum(df_for_seas)

            sc_pct = fwd_info["seasonal_change_pct"] if fwd_info else None
            fwd_window_str = "–".join([fwd_info["forward_labels"][0], fwd_info["forward_labels"][-1]]) if fwd_info else "3–6 Mo"

            reasons = []
            score = 0
            if marg_now is not None and marg_now >= target_margin_pct:
                score += 2
                reasons.append(f"Current price leaves **{marg_now:.1f}%** net margin to Ceiling (beats {target_margin_pct}% target).")
            elif marg_flr is not None and marg_flr >= target_margin_pct:
                reasons.append(f"Channel works from the Floor (**{marg_flr:.1f}%** margin), but buying at **${cur_price:.2f}** only leaves **{marg_now:.1f}%**.")
            else:
                score -= 2
                reasons.append(f"Channel spread (${floor_val:.2f} → ${ceiling_val:.2f}) is too narrow after eBay fees to hit {target_margin_pct}%.")

            if ch_pos_pct <= 35:
                score += 1
                reasons.append(f"Trading in the lower zone of its 2-year channel (**{ch_pos_pct:.0f}%** from Floor).")
            elif ch_pos_pct >= 70:
                score -= 2
                reasons.append(f"Already near/above the 2-year Ceiling (**{ch_pos_pct:.0f}%**) — unfavorable risk/reward.")

            if sc_pct is not None:
                if sc_pct >= 5.0:
                    score += 1
                    reasons.append(f"Historical seasonality tilts **upward ({sc_pct:+.1f}%)** over **{fwd_window_str}** (peak: {fwd_info['best_fwd_month']}).")
                elif sc_pct <= -5.0:
                    score -= 1
                    reasons.append(f"Historical seasonality tilts **downward ({sc_pct:+.1f}%)** over **{fwd_window_str}**.")
                else:
                    reasons.append(f"Historical seasonality is roughly **flat ({sc_pct:+.1f}%)** over **{fwd_window_str}**.")

            if mom_90d is not None:
                if mom_90d <= -12.0:
                    score -= 1
                    reasons.append(f"90-day momentum is falling sharply (**{mom_90d:+.1f}%**) — watch for stabilization before buying.")
                elif mom_90d >= 8.0:
                    reasons.append(f"90-day momentum is rising (**{mom_90d:+.1f}%**).")
                else:
                    reasons.append(f"90-day momentum is steady (**{mom_90d:+.1f}%**).")

            if score >= 3:
                st.success(f"✅ **FAVORABLE FLIP CANDIDATE** — Buy near **${min(cur_price, max_buy_for_ceil):.2f}** or lower, target **${ceiling_val:.2f}** exit.")
            elif score >= 0:
                st.warning(f"🟡 **NEUTRAL / WAIT FOR BETTER ENTRY** — Target buy at or below **${max_buy_for_ceil:.2f}** (near **${floor_val:.2f}** Floor) for {target_margin_pct}%+ margin.")
            else:
                st.error("🛑 **CAUTION / PASS FOR NOW** — Weak spread, high channel position, or seasonal headwind.")

            for r_line in reasons:
                st.markdown(f"* {r_line}")

            st.caption(
                "Note: Historical channels and monthly seasonality reflect past market cycles, not guarantees—injuries, trades, call-ups, "
                "or roster changes can override historical patterns."
            )

            sk1, sk2, sk3, sk4 = st.columns(4)
            sk1_sub = f"vs {fwd_info['cur_month_name']} baseline ({fwd_info['fwd_sales_total']} fwd sales)" if fwd_info else None
            sk1.metric(
                f"Est. 3–6 Mo Seasonal Tilt ({fwd_window_str})",
                f"{sc_pct:+.1f}%" if sc_pct is not None else "Insufficient Data",
                sk1_sub
            )
            sk2.metric("Best Month in 3–6 Mo Window", fwd_info["best_fwd_month"] if (fwd_info and fwd_info["best_fwd_month"]) else "N/A")
            sk3.metric("90-Day Momentum (30d vs Prior 60d)", f"{mom_90d:+.1f}%" if mom_90d is not None else "N/A")
            sk4.metric("Alt Confidence", str(av_meta["confidence"]) if av_meta.get("confidence") is not None else "N/A")

            if seas_df is not None:
                st.caption("**Historical Monthly Median Price (Jan–Dec)**")
                st.bar_chart(seas_df.set_index("Month")["Median ($)"].fillna(0))
                with st.expander("View Monthly Seasonality Table & Recent Sales"):
                    st.dataframe(seas_df, hide_index=True, use_container_width=True)
                    st.dataframe(
                        df_2y.sort_values("Date", ascending=False).head(50),
                        column_config={
                            "Price ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "URL": st.column_config.LinkColumn("Link", display_text="View"),
                        },
                        hide_index=True,
                        use_container_width=True,
                    )

        with st.expander("🔧 Raw /v1/alt/sales JSON (Debug — Gem Rate Stripped)"):
            st.json(strip_gem_rate_keys(t2["raw_json"]))
