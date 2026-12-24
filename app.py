import streamlit as st
import pandas as pd
import requests
import base64
import re
import uuid
import calendar
from datetime import datetime, date, timezone, timedelta
from zoneinfo import ZoneInfo

# --- Page Config ---
st.set_page_config(page_title="Grassi Cards: Pro Arbitrage Scanner", layout="wide")
st.title("📈 Grassi Cards: Pro Arbitrage Scanner")

COMPSNIPER_BASE = "https://api.compsniper.com"

# --- Search Modes ---
MODE_FLIP_GRADED = "🔄 Flip a Graded Card"
MODE_RAW_PSA = "💎 Buy Raw & Grade with PSA"
MODE_PC = "🏛️ Buy & Keep (Personal Collection)"

DEFAULT_BASE_EXCLUDES = (
    "refractor, auto, autograph, mojo, shimmer, speckle, raywave, sapphire, mega, "
    "silver, holo, x-fractor, xfractor, atomic, lava, wave, ice, hyper, "
    "scope, disco, mosaic, checkerboard, tiger, zebra, lazer, pulsar, snakeskin, "
    "negative, variation, genesis, pandora, gold, blue, green, purple, "
    "orange, red, pink, black, aqua, yellow, fuchsia, platinum, superfractor, "
    "printing plate, numbered"
)

RAW_GRADING_EXCLUDES = [
    "psa", "bgs", "sgc", "cgc", "csg", "hga", "beckett", "graded", "slab", "slabbed"
]

PSA_SET_PARALLEL_EXCLUDES = [
    "auto", "autograph", "patch", "relic", "jersey", "memorabilia",
    "silver", "refractor", "mojo", "shimmer", "speckle", "sapphire", "mega",
    "holo", "x-fractor", "xfractor", "atomic", "lava", "wave", "ice", "hyper",
    "scope", "disco", "mosaic", "checkerboard", "tiger", "zebra", "lazer",
    "laser", "pulsar", "snakeskin", "negative", "variation", "image variation",
    "no huddle", "fast break", "neon", "genesis", "pandora", "camo", "choice",
    "gold", "blue", "green", "purple", "orange", "red", "pink", "black",
    "aqua", "yellow", "white", "fuchsia", "platinum", "bronze", "press proof",
    "superfractor", "printing plate", "cracked ice", "flash", "reactive", "die cut",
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

# Verified active PSA trading card tiers (psacard.com/services/tradingcardgrading, Dec 2026)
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
     "note": "Includes premium imaging & grader notes"},
    {"name": "Premier", "price": 599.00, "max_insured": 10000, "min_days": 7, "max_days": 10,
     "note": "Formerly Walk-Through"},
    {"name": "Premium 1", "price": 999.00, "max_insured": 25000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
    {"name": "Premium 2", "price": 1999.00, "max_insured": 50000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
    {"name": "Premium 3", "price": 2999.00, "max_insured": 100000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
    {"name": "Premium 5", "price": 4999.00, "max_insured": 250000, "min_days": 7, "max_days": 10,
     "note": "High-value tier"},
    {"name": "Premium 10", "price": 9999.00, "max_insured": 350000, "min_days": 7, "max_days": 10,
     "note": "+$399 per $10k over $350k"},
]
PSA_TIER_MAP = {t["name"]: t for t in PSA_SERVICE_LEVELS}
DEFAULT_PSA_TIERS = ["Bulk", "Value", "Standard", "Priority", "Express", "Super Express", "Premier"]

MAX_COMPS = 10

def get_eastern_tz():
    """Returns America/New_York tzinfo with a safe UTC-5 fallback on Windows."""
    try:
        return ZoneInfo("America/New_York")
    except Exception:
        return timezone(timedelta(hours=-5))

EASTERN_TZ = get_eastern_tz()

def load_secret(key_name):
    """Safely reads from st.secrets without crashing if no secrets file exists."""
    try:
        return st.secrets.get(key_name, "")
    except Exception:
        return ""

# --- Initialize Session State ---
for state_key in (
    "scan_results", "price_guide_data", "psa_search_data", "psa_set_data",
    "psa_card_data", "alt_sales_data", "research_data", "research_pages",
    "cert_lookup_data"
):
    if state_key not in st.session_state:
        st.session_state[state_key] = None

# --- Generic Safe Parsing Helpers ---
def first_not_none(*values):
    """Returns the first argument that is not None (preserving valid 0 / 0.0 values)."""
    for v in values:
        if v is not None:
            return v
    return None

def clean_float(val, default=None):
    """Safely parses numbers, '$1,234.50' strings, or {'value': ...} dicts."""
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
    """Parses ISO-8601 or YYYY-MM-DD strings into a timezone-aware UTC datetime."""
    if not date_str:
        return None
    s = str(date_str).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None

def add_business_days(start_dt, business_days):
    """Adds business days (skipping Sat/Sun) to a date."""
    cur = start_dt
    added = 0
    target = max(0, int(round(business_days)))
    while added < target:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur

def strip_gem_rate_keys(obj):
    """Removes gemRate fields recursively so graded searches never expose gem rate data."""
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
    """Returns a concise HTTP status + body message for easier API debugging."""
    body = (resp.text or "").strip().replace("\n", " ")
    if len(body) > 300:
        body = body[:300] + "..."
    return f"HTTP {resp.status_code}: {body or resp.reason}"

def compsniper_get(api_key, path, params, timeout=25):
    """Calls a CompSniper GET endpoint with Bearer auth and clear error reporting."""
    url = f"{COMPSNIPER_BASE}{path}"
    headers = {"Authorization": f"Bearer {api_key.strip()}"}
    resp = requests.get(url, headers=headers, params=params, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"CompSniper {path} failed ({format_http_error(resp)})")
    return resp.json()

def extract_legacy_ebay_id(ebay_item_id):
    """Converts Browse API ID ('v1|237255617380|0') into plain numeric itemId."""
    s = str(ebay_item_id or "").strip()
    if "|" in s:
        parts = s.split("|")
        if len(parts) >= 2 and parts[1].isdigit():
            return parts[1]
    return s

def extract_comp_price(item):
    """Prefers acceptedOfferPrice when found, else falls back to soldPrice/price/averageSoldPrice."""
    status = str(item.get("acceptedOfferPriceStatus", "")).strip().lower()
    accepted = clean_float(item.get("acceptedOfferPrice"))
    sold = clean_float(item.get("soldPrice"))
    avg_multi = clean_float(item.get("averageSoldPrice"))
    fallback = clean_float(first_not_none(item.get("price"), item.get("amount"), item.get("priceUsd")))

    if status == "found" and accepted is not None and accepted > 0:
        return accepted, "Accepted BO"
    if accepted is not None and accepted > 0 and sold is None:
        return accepted, "Accepted BO"
    if sold is not None and sold > 0:
        return sold, "Sold Price"
    if fallback is not None and fallback > 0:
        return fallback, "Sold Price"
    if avg_multi is not None and avg_multi > 0:
        return avg_multi, "Multi-Unit Avg"
    return 0.0, "N/A"

def extract_heading_id_from_url(url_str):
    """Extracts trailing numeric PSA headingId from populationUrl."""
    if not url_str:
        return ""
    m = re.search(r"/(\d+)/?$", str(url_str).strip())
    return m.group(1) if m else ""

# --- Fee, Return Shipping, Net Profit & Grading EV Helpers ---
def calc_psa_return_ship_per_card(num_cards, est_card_val):
    """
    Estimates PSA domestic insured return postage per card (psacard.com/submissions/postage).
    """
    n = max(1, int(num_cards))
    agg_val = n * max(0.0, float(est_card_val or 0.0))

    if agg_val <= 2000:
        base_1_4, base_5_9, base_10_19, extra = 19.99, 24.99, 29.99, 0.39
    elif agg_val <= 12500:
        base_1_4, base_5_9, base_10_19, extra = 34.99, 39.99, 44.99, 0.39
    elif agg_val <= 25000:
        base_1_4, base_5_9, base_10_19, extra = 49.99, 54.99, 59.99, 0.39
    elif agg_val <= 50000:
        base_1_4, base_5_9, base_10_19, extra = 59.99, 64.99, 69.99, 0.39
    else:
        base_1_4, base_5_9, base_10_19, extra = 69.99, 74.99, 79.99, 0.69

    if n <= 4:
        total = base_1_4
    elif n <= 9:
        total = base_5_9
    elif n <= 19:
        total = base_10_19
    else:
        total = base_10_19 + ((n - 19) * extra)

    return round(total / n, 2), round(total, 2), agg_val

def calc_ebay_fees(sale_price, is_store=False, promoted_pct=3.5):
    """
    Calculates eBay Trading Card FVF, per-order fee, and Promoted Listings fee.
    - Standard: 13.25% up to $7,500 per item (2.35% above)
    - Store (Basic+): 12.35% up to $2,500 per item (2.35% above)
    - Per-order fee: $0.30 at $10 or less / $0.40 over $10
    Assumes buyer-paid shipping covers outbound postage.
    """
    if sale_price is None or sale_price <= 0:
        return 0.0, 0.0, 0.0
    threshold = 2500.0 if is_store else 7500.0
    base_rate = 0.1235 if is_store else 0.1325
    fvf = (min(sale_price, threshold) * base_rate) + (max(0.0, sale_price - threshold) * 0.0235)
    per_order = 0.30 if sale_price <= 10.0 else 0.40
    promoted = sale_price * (promoted_pct / 100.0)
    return fvf, per_order, promoted

def calc_flip_metrics(buy_total_cost, est_exit_price, is_store=False, promoted_pct=3.5):
    """Returns (net_profit, net_margin_pct, net_proceeds) for flipping at est_exit_price."""
    if est_exit_price is None or est_exit_price <= 0:
        return None, None, 0.0
    fvf, per_order, promoted = calc_ebay_fees(est_exit_price, is_store=is_store, promoted_pct=promoted_pct)
    net_proceeds = est_exit_price - fvf - per_order - promoted
    net_profit = net_proceeds - buy_total_cost
    net_margin_pct = (net_profit / est_exit_price) * 100.0
    return round(net_profit, 2), round(net_margin_pct, 1), round(net_proceeds, 2)

def calc_max_buy_for_margin(est_exit_price, target_margin_pct, is_store=False, promoted_pct=3.5):
    """Returns max all-in buy cost to hit target_margin_pct on est_exit_price."""
    if est_exit_price is None or est_exit_price <= 0:
        return 0.0
    _, _, net_proceeds = calc_flip_metrics(0.0, est_exit_price, is_store=is_store, promoted_pct=promoted_pct)
    return max(0.0, round(net_proceeds - (est_exit_price * (target_margin_pct / 100.0)), 2))

def calc_psa_ev_for_exit(raw_cost, tier_total_cost, gem_rate_pct, exit_psa10, exit_psa9, is_store, promoted_pct):
    """Computes simplified 2-outcome PSA 10 / PSA 9 EV profit, margin %, and best-case PSA 10 profit."""
    _, _, net10 = calc_flip_metrics(0.0, exit_psa10, is_store=is_store, promoted_pct=promoted_pct)
    _, _, net9 = calc_flip_metrics(0.0, exit_psa9, is_store=is_store, promoted_pct=promoted_pct)
    gr = max(0.0, min(1.0, gem_rate_pct / 100.0))
    ev_gross = (gr * exit_psa10) + ((1.0 - gr) * exit_psa9)
    ev_net_after_grade = (gr * net10) + ((1.0 - gr) * net9) - tier_total_cost
    ev_profit = ev_net_after_grade - raw_cost
    ev_margin = (ev_profit / ev_gross * 100.0) if ev_gross > 0 else 0.0
    best_case_profit = net10 - tier_total_cost - raw_cost
    return round(ev_net_after_grade, 2), round(ev_profit, 2), round(ev_margin, 1), round(best_case_profit, 2)

# --- Seasonality Helper ---
def compute_monthly_seasonality(df_hist, agg_method="Median"):
    """Computes Jan–Dec price statistics and seasonal multiplier relative to annual baseline."""
    if df_hist is None or df_hist.empty:
        return None, {}, {}
    tmp = df_hist.copy()
    tmp["Month"] = pd.to_datetime(tmp["Date"]).dt.month

    annual_ref = float(tmp["Price ($)"].median() if agg_method == "Median" else tmp["Price ($)"].mean())
    if annual_ref <= 0:
        return None, {}, {}

    rows = []
    idx_map = {}
    cnt_map = {}
    for m in range(1, 13):
        sub = tmp[tmp["Month"] == m]["Price ($)"]
        cnt = int(len(sub))
        cnt_map[m] = cnt
        if cnt > 0:
            val = float(sub.median() if agg_method == "Median" else sub.mean())
            mult = val / annual_ref
            idx_map[m] = mult
            rows.append({
                "Month #": m,
                "Month": calendar.month_abbr[m],
                f"{agg_method} ($)": round(val, 2),
                "Low ($)": round(float(sub.min()), 2),
                "High ($)": round(float(sub.max()), 2),
                "vs Annual Avg (%)": round((mult - 1.0) * 100.0, 1),
                "Sales": cnt,
                "Reliability": "⚠️ Low sample (<3)" if cnt < 3 else "✅ Good",
            })
        else:
            idx_map[m] = 1.0
            rows.append({
                "Month #": m,
                "Month": calendar.month_abbr[m],
                f"{agg_method} ($)": None,
                "Low ($)": None,
                "High ($)": None,
                "vs Annual Avg (%)": None,
                "Sales": 0,
                "Reliability": "— No data (1.0x)",
            })
    return pd.DataFrame(rows), idx_map, cnt_map

# --- Sidebar: Credentials & Settings ---
with st.sidebar:
    st.header("🔑 eBay Browse API Credentials")
    EBAY_APP_ID = st.text_input(
        "App ID (Client ID)", value=load_secret("EBAY_APP_ID"), type="password"
    ).strip()
    EBAY_CERT_ID = st.text_input(
        "Cert ID (Client Secret)", value=load_secret("EBAY_CERT_ID"), type="password"
    ).strip()

    st.divider()
    st.header("🎯 CompSniper API")
    COMPSNIPER_API_KEY = st.text_input(
        "CompSniper API Key", value=load_secret("COMPSNIPER_API_KEY"), type="password",
        help="Starts with cs_live_. Leave blank to enter sold comps manually."
    ).strip()

    st.divider()
    st.header("💰 Fee & Profit Defaults")
    ebay_fee_tier = st.selectbox(
        "eBay Trading Card Fee Tier",
        [
            "Standard (13.25% up to $7,500)",
            "eBay Store (12.35% up to $2,500)"
        ],
        index=0,
        help="2.35% above threshold; plus $0.30/order at $10 or less, or $0.40/order over $10."
    )
    is_ebay_store = ebay_fee_tier.startswith("eBay Store")
    promoted_pct = st.slider(
        "Promoted Listings Ad Rate (%)",
        min_value=0.0, max_value=15.0, value=3.5, step=0.5,
        help="Used in Flip Graded and Buy Raw & Grade modes. Buyer-paid shipping covers postage."
    )
    target_margin_pct = st.slider(
        "Target Net Margin Flag (%)",
        min_value=5, max_value=40, value=15, step=1,
        help="15% minimum (15%–20% typical flip target). Ignored in Personal Collection mode."
    )

    st.divider()
    st.header("⚙️ Deal & Filter Settings")
    discount_pct = st.slider("Target Discount Below Comp (%)", 5, 35, 10)
    default_slab_shipping = st.number_input("Fallback Graded Slab Shipping ($)", value=6.00, step=0.50)
    default_raw_shipping = st.number_input("Fallback Raw Card Shipping ($)", value=1.50, step=0.50)
    stale_days_threshold = st.number_input("Stale Inventory Threshold (Days)", value=30, step=5)
    casual_seller_max_fb = st.number_input("Casual Seller Max Feedback", value=100, step=25)
    max_auction_bids = st.number_input("Low-Bid Auction Max Bids", value=5, step=1)
    auction_hours_left = st.number_input("Off-Peak / Low-Bid Window (Hours)", value=3, step=1)

# --- Parallel, Card Number, Grade & Query Helpers ---
def get_effective_excludes(exclude_csv, player="", card_set="", specific_parallel=""):
    """Prevents an exclusion word from blocking terms that belong to the Set Name or Player Name."""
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

def build_search_query(player, card_set, condition_type, grade, mode, specific_parallel, exclude_csv, card_num=""):
    """Builds the search query for Graded or Raw cards with card number and negative exclusions."""
    parts = [player.strip()]
    if card_set and card_set.strip():
        parts.append(card_set.strip())
    if card_num and card_num.strip():
        parts.append(card_num.strip().lstrip("#").strip())
    if mode == "Specific Parallel" and specific_parallel.strip():
        parts.append(specific_parallel.strip())
    if condition_type == "Graded" and grade and grade.strip():
        parts.append(grade.strip())

    query = " ".join(parts)
    neg_tokens = []
    if condition_type == "Raw (Ungraded)":
        neg_tokens.extend([f"-{g}" for g in ["PSA", "BGS", "SGC", "CGC", "CSG", "HGA", "graded", "slab"]])

    if mode in ("Base Only", "Specific Parallel"):
        excludes = get_effective_excludes(exclude_csv, player, card_set, specific_parallel)
        single_word_excludes = [w for w in excludes if " " not in w]
        neg_tokens.extend([f"-{w}" for w in single_word_excludes])

    for tok in neg_tokens[:22]:
        candidate = f"{query} {tok}".strip()
        if len(candidate) <= 320:
            query = candidate
        else:
            break
    return query

def _has_keyword(text, keywords):
    """Matches any keyword or phrase on whole-word boundaries."""
    return any(re.search(rf"\b{re.escape(kw)}\b", text) for kw in keywords)

def _insert_brand(set_str, brand):
    """Inserts brand after a leading year (e.g., 2024 or 2024-25), else prepends it."""
    if re.match(r"^\d{4}(?:-\d{2,4})?\s+", set_str):
        return re.sub(r"^(\d{4}(?:-\d{2,4})?)\s+", rf"\1 {brand} ", set_str, count=1)
    return f"{brand} {set_str}"

def build_default_psa_query(set_name, player_name, card_number, specific_parallel):
    """Formats a PSA-friendly catalog query (adds 'Panini' or 'Topps' for standalone sub-brands if omitted)."""
    s = set_name.strip()
    s_lower = s.lower()
    has_known_brand = _has_keyword(s_lower, {"panini", "topps", "bowman"})

    if not has_known_brand:
        if _has_keyword(s_lower, PANINI_BRAND_KEYWORDS):
            s = _insert_brand(s, "Panini")
        elif _has_keyword(s_lower, TOPPS_BRAND_KEYWORDS):
            s = _insert_brand(s, "Topps")

    clean_num = card_number.strip().lstrip("#").strip() if card_number else ""
    parts = [s, player_name.strip(), clean_num, specific_parallel.strip()]
    return " ".join(p for p in parts if p)

def build_research_keyword(player, card_set, card_num, condition_type, grade, mode, specific_parallel):
    """Builds a shorter positive-only keyword for /v1/research/sold (every word must appear in titles)."""
    parts = []
    if card_set and card_set.strip():
        parts.append(card_set.strip())
    parts.append(player.strip())
    if card_num and card_num.strip():
        parts.append(card_num.strip().lstrip("#").strip())
    if mode == "Specific Parallel" and specific_parallel.strip():
        parts.append(specific_parallel.strip())
    if condition_type == "Graded" and grade and grade.strip():
        parts.append(grade.strip())
    return " ".join(parts)

def matches_card_number(title, card_num):
    """Matches #307, # 307, 307, or BCP-50 while ignoring serial numbers like /307."""
    if not card_num or not card_num.strip():
        return True
    clean_num = card_num.strip().lstrip("#").strip()
    pattern = rf"(?<!/)(?:^|[\s#(-])#?\s*{re.escape(clean_num)}\b"
    return bool(re.search(pattern, title, re.IGNORECASE))

def matches_grade_condition(title, condition_type, grade):
    """Enforces target grade for Graded searches, or rejects slabs for Raw searches."""
    if condition_type == "Raw (Ungraded)":
        for g_word in RAW_GRADING_EXCLUDES:
            if re.search(rf"\b{re.escape(g_word)}\b", title, re.IGNORECASE):
                return False
        return True

    if condition_type == "Graded" and grade and grade.strip():
        grade_parts = [re.escape(p) for p in grade.strip().split()]
        grade_pattern = r"\b" + r"\s*".join(grade_parts) + r"\b"
        return bool(re.search(grade_pattern, title, re.IGNORECASE))
    return True

def matches_card_filter(
    title, condition_type, grade, mode, specific_parallel,
    exclude_csv, exclude_numbered, player="", card_set="", card_num=""
):
    """Whole-word title filter enforcing condition/grade, card number, and parallel rules."""
    if not title:
        return False
    if not matches_grade_condition(title, condition_type, grade):
        return False
    if not matches_card_number(title, card_num):
        return False

    if mode == "Specific Parallel" and specific_parallel.strip():
        if not re.search(rf"\b{re.escape(specific_parallel.strip())}\b", title, re.IGNORECASE):
            return False

    if mode in ("Base Only", "Specific Parallel"):
        if exclude_numbered and re.search(r"(?:/|\bout of\s*)\d+", title, re.IGNORECASE):
            return False
        for w in get_effective_excludes(exclude_csv, player, card_set, specific_parallel):
            if re.search(rf"\b{re.escape(w)}\b", title, re.IGNORECASE):
                return False
    return True

def filter_psa_set_cards(cards, card_num, mode, specific_parallel="", set_name="", player_name=""):
    """Filters /v1/psa/set rows locally to exact card # and Base-only vs Specific Parallel."""
    clean_num = card_num.strip().lstrip("#").strip()
    protected = f"{set_name} {player_name} {specific_parallel}".lower()
    protected_words = set(re.findall(r"\b\w+\b", protected))
    active_excludes = [
        w for w in PSA_SET_PARALLEL_EXCLUDES
        if w not in protected_words and not re.search(rf"\b{re.escape(w)}\b", protected)
    ]

    matches = []
    for c in cards:
        if not isinstance(c, dict):
            continue
        row_num = str(first_not_none(c.get("cardNumber"), c.get("number"), "")).lstrip("#").strip()
        desc = str(first_not_none(c.get("description"), c.get("name"), "")).strip()
        if clean_num and row_num.lower() != clean_num.lower():
            continue
        if player_name and player_name.lower() not in desc.lower():
            continue

        if mode == "Specific Parallel" and specific_parallel.strip():
            if not re.search(rf"\b{re.escape(specific_parallel.strip())}\b", desc, re.IGNORECASE):
                continue
            if "auto" not in specific_parallel.lower() and re.search(r"\b(auto|autograph)\b", desc, re.IGNORECASE):
                continue
        elif mode == "Base Only":
            if re.search(r"(?:/|\bout of\s*)\d+", desc, re.IGNORECASE):
                continue
            if any(re.search(rf"\b{re.escape(w)}\b", desc, re.IGNORECASE) for w in active_excludes):
                continue
        matches.append(c)

    matches.sort(key=lambda c: len(str(first_not_none(c.get("description"), c.get("name"), ""))))
    return matches

# --- eBay Browse API Helpers ---
@st.cache_data(ttl=6000)
def get_ebay_oauth_token(app_id, cert_id):
    url = "https://api.ebay.com/identity/v1/oauth2/token"
    credentials = f"{app_id}:{cert_id}"
    encoded_creds = base64.b64encode(credentials.encode()).decode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {encoded_creds}",
    }
    data = {
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }
    resp = requests.post(url, headers=headers, data=data, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"eBay OAuth failed ({format_http_error(resp)})")
    return resp.json()["access_token"]

def search_browse_api(token, query, filter_str="", sort="newlyListed", limit=50):
    url = "https://api.ebay.com/buy/browse/v1/item_summary/search"
    headers = {
        "Authorization": f"Bearer {token}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
    }
    params = {"q": query, "limit": limit, "sort": sort}
    if filter_str:
        params["filter"] = filter_str
    resp = requests.get(url, headers=headers, params=params, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"eBay Browse API failed ({format_http_error(resp)})")
    return resp.json()

@st.cache_data(ttl=1800)
def get_item_watch_count(token, item_id):
    url = f"https://api.ebay.com/buy/browse/v1/item/{item_id}"
    headers = {
        "Authorization": f"Bearer {token}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("watchCount", "N/A")
    except Exception:
        pass
    return "N/A"

# --- CompSniper Cached API Helpers ---
@st.cache_data(ttl=3600)
def fetch_compsniper_scrape_cached(api_key, search_query):
    params = {
        "keyword": search_query,
        "ebaySite": "ebay.com",
        "bestOfferPrice": "true",
        "relevance": "true",
    }
    return compsniper_get(api_key, "/v1/scrape", params, timeout=25)

@st.cache_data(ttl=86400)
def fetch_item_price_guide_cached(api_key, legacy_item_id):
    """1 credit: returns eBay Price Guide card match, PSA specId, and PSA/CGC pop by grade."""
    return compsniper_get(
        api_key, "/v1/items/details", {"itemId": str(legacy_item_id).strip(), "priceGuide": "true"}, timeout=25
    )

@st.cache_data(ttl=3600)
def fetch_compsniper_psa_search_cached(api_key, keyword):
    params = {"keyword": keyword.strip(), "count": "20"}
    return compsniper_get(api_key, "/v1/psa/search", params, timeout=25)

@st.cache_data(ttl=86400)
def fetch_compsniper_psa_set_cached(api_key, heading_id):
    """1 credit per set (cached 24h): pulls population of every card in the set."""
    return compsniper_get(api_key, "/v1/psa/set", {"headingId": str(heading_id).strip()}, timeout=45)

@st.cache_data(ttl=3600)
def fetch_compsniper_psa_card_cached(api_key, query_text="", spec_id=""):
    if spec_id and spec_id.strip():
        params = {"specId": spec_id.strip(), "timeRange": "0", "count": "20"}
    else:
        params = {"keyword": query_text.strip(), "timeRange": "0", "count": "20"}
    return compsniper_get(api_key, "/v1/psa/card", params, timeout=25)

@st.cache_data(ttl=3600)
def fetch_compsniper_alt_sales_cached(api_key, keyword, grader="PSA", grade="10", count=1000):
    """1 credit: up to 1,000 multi-year sales across eBay, Alt, Goldin, PWCC, Heritage, Fanatics Collect, etc."""
    params = {
        "keyword": keyword.strip(),
        "count": str(int(count)),
        "page": "1",
    }
    if grader:
        params["grader"] = grader
    if grade:
        params["grade"] = str(grade)
    return compsniper_get(api_key, "/v1/alt/sales", params, timeout=60)

@st.cache_data(ttl=3600)
def fetch_compsniper_research_cached(api_key, keyword, page=1):
    today_utc = datetime.now(timezone.utc).date()
    start_date = (today_utc - timedelta(days=1094)).strftime("%Y-%m-%d")
    end_date = today_utc.strftime("%Y-%m-%d")
    params = {
        "keyword": keyword.strip(),
        "startDate": start_date,
        "endDate": end_date,
        "sort": "lastSoldDescending",
        "limit": "50",
        "page": str(int(page)),
        "singleUnitOnly": "true",
        "relevance": "true",
    }
    return compsniper_get(api_key, "/v1/research/sold", params, timeout=60)

@st.cache_data(ttl=3600)
def fetch_compsniper_cardladder_cert_cached(api_key, cert_num, grader):
    params = {"cert": cert_num.strip(), "grader": grader.lower()}
    return compsniper_get(api_key, "/v1/cardladder/cert", params, timeout=25)

@st.cache_data(ttl=86400)
def fetch_compsniper_psa_cert_cached(api_key, cert_num):
    params = {"cert": cert_num.strip(), "count": "10"}
    return compsniper_get(api_key, "/v1/psa/cert", params, timeout=25)

# --- Response Parsers ---
def parse_compsniper_scrape(
    data, fallback_ship, condition_type, grade, mode, specific_parallel,
    exclude_csv, exclude_numbered, player="", card_set="", card_num="", max_comps=MAX_COMPS
):
    payload = data.get("data", data) if isinstance(data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []
    comp_records = []
    sold_30d = 0
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)

    for item in items:
        title = item.get("title", "")
        if not matches_card_filter(
            title, condition_type, grade, mode, specific_parallel, exclude_csv, exclude_numbered,
            player=player, card_set=card_set, card_num=card_num
        ):
            continue

        price, price_source = extract_comp_price(item)
        raw_ship = item.get("shippingPrice") if item.get("shippingPrice") is not None else item.get("shipping")
        ship = clean_float(raw_ship, default=fallback_ship)

        sold_date_str = item.get("endedAt") or item.get("soldDate") or item.get("date") or ""
        sold_dt = parse_iso_date(sold_date_str)
        display_date = sold_dt.strftime("%Y-%m-%d") if sold_dt else "N/A"
        if sold_dt and sold_dt >= cutoff_30d:
            sold_30d += 1

        if price > 0:
            comp_records.append({
                "Date": display_date,
                "Title": title,
                "Price Source": price_source,
                "Sold Price ($)": round(price, 2),
                "Shipping ($)": round(ship, 2),
                "Total ($)": round(price + ship, 2),
                "URL": item.get("url") or item.get("itemWebUrl") or None,
            })

    stats = payload.get("stats") or payload.get("summary") or {}
    if not isinstance(stats, dict):
        stats = {}
    p25 = clean_float(first_not_none(stats.get("p25"), payload.get("p25")))
    p75 = clean_float(first_not_none(stats.get("p75"), payload.get("p75")))
    return comp_records[:max_comps], sold_30d, p25, p75

def parse_psa_search_options(raw_search):
    """Parses /v1/psa/search response using full description, sorted shortest-first."""
    payload = raw_search.get("data", raw_search) if isinstance(raw_search, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("cards") or []
    parsed_entries = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            spec_id = str(first_not_none(it.get("specId"), it.get("id"), "")).strip()
            if not spec_id:
                continue
            desc = str(it.get("description") or "").strip()
            if desc:
                display_text = desc
            else:
                year = str(it.get("year") or "").strip()
                set_nm = str(it.get("setName") or it.get("set") or "").strip()
                c_num = str(it.get("cardNumber") or it.get("number") or "").strip()
                subj = str(it.get("subject") or it.get("player") or it.get("name") or "").strip()
                var = str(it.get("variety") or it.get("parallel") or "").strip()
                display_text = " ".join(p for p in [year, set_nm, c_num, subj] if p)
                if var:
                    display_text = f"{display_text} — [{var}]"
            parsed_entries.append((len(display_text), spec_id, f"{display_text} (specId: {spec_id})"))
    parsed_entries.sort(key=lambda x: x[0])
    return [(spec_id, label) for _, spec_id, label in parsed_entries]

def parse_psa_card_summary(raw_data):
    """Extracts matched card description, gem rate, pop counts, priceByGrade, headingId, and sample certs."""
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}

    card_obj = payload.get("card") if isinstance(payload.get("card"), dict) else {}
    matched_spec_id = str(first_not_none(card_obj.get("specId"), payload.get("specId"), "")).strip()
    pop_url = card_obj.get("populationUrl") or payload.get("populationUrl") or ""
    heading_id = extract_heading_id_from_url(pop_url)

    matched_desc = str(card_obj.get("description") or "").strip()
    if matched_desc:
        matched_title = matched_desc
    else:
        matched_parts = [
            card_obj.get("year"),
            card_obj.get("setName") or card_obj.get("set"),
            card_obj.get("cardNumber") or card_obj.get("number"),
            card_obj.get("subject") or card_obj.get("name"),
        ]
        matched_title = " ".join(str(p).strip() for p in matched_parts if p)
        matched_variety = str(card_obj.get("variety") or card_obj.get("parallel") or "").strip()
        if matched_title and matched_variety:
            matched_title = f"{matched_title} — [{matched_variety}]"

    pop_obj = payload.get("population") or payload.get("popReport") or payload.get("pop") or {}
    if not isinstance(pop_obj, dict):
        pop_obj = {}

    def get_grade_pop(target_grade_str):
        target_norm = str(target_grade_str).lower().replace("psa", "").strip()
        grades_list = pop_obj.get("grades")
        if isinstance(grades_list, list):
            for entry in grades_list:
                if not isinstance(entry, dict):
                    continue
                g_val = str(entry.get("grade", "")).lower().replace("psa", "").strip()
                if g_val == target_norm:
                    direct = first_not_none(
                        entry.get("count"), entry.get("pop"), entry.get("population"), entry.get("total")
                    )
                    if direct is not None:
                        return clean_float(direct)
                    for k, v in entry.items():
                        if k.lower() not in ("grade", "qualifier", "qualifiers", "pct", "percentage"):
                            num = clean_float(v)
                            if num is not None:
                                return num
        payload_grades = payload.get("grades") if isinstance(payload.get("grades"), dict) else {}
        for container in (pop_obj, payload_grades):
            for key in (target_norm, f"psa{target_norm}", f"PSA {target_norm}"):
                if key in container:
                    val = container[key]
                    if isinstance(val, dict):
                        return clean_float(
                            first_not_none(val.get("count"), val.get("pop"), val.get("population"), val.get("total"))
                        )
                    return clean_float(val)
        return None

    pop_10 = get_grade_pop("10")
    pop_9 = get_grade_pop("9")
    total_pop = clean_float(
        first_not_none(
            pop_obj.get("total"), pop_obj.get("totalGraded"),
            payload.get("totalPop"), payload.get("totalGraded"),
        )
    )
    gem_rate = clean_float(
        first_not_none(pop_obj.get("gemRate"), payload.get("gemRate"), payload.get("psa10GemRate"))
    )
    if gem_rate is not None and 0 < gem_rate <= 1.0:
        gem_rate = gem_rate * 100.0
    elif gem_rate is None and pop_10 is not None and total_pop is not None and total_pop > 0:
        gem_rate = (pop_10 / total_pop) * 100.0

    price_rows = []
    psa10_est = None
    psa9_est = None
    raw_est = None
    price_source = (
        payload.get("priceByGrade") or payload.get("prices")
        or payload.get("gradeStats") or payload.get("stats")
    )

    def handle_price_entry(grade_label, v):
        nonlocal psa10_est, psa9_est, raw_est
        if not isinstance(v, dict):
            return
        avg_p = clean_float(first_not_none(v.get("averagePrice"), v.get("average"), v.get("avg"), v.get("median")))
        latest_p = clean_float(first_not_none(v.get("latestPrice"), v.get("latest"), v.get("lastSale")))
        min_p = clean_float(first_not_none(v.get("minPrice"), v.get("min"), v.get("low"), v.get("minimum")))
        max_p = clean_float(first_not_none(v.get("maxPrice"), v.get("max"), v.get("high"), v.get("maximum")))
        cnt = clean_float(first_not_none(v.get("sales"), v.get("count"), v.get("salesCount")))
        if any(x is not None for x in (avg_p, latest_p, min_p, max_p)):
            price_rows.append({
                "Grade": str(grade_label).upper(),
                "Latest ($)": latest_p,
                "Average ($)": avg_p,
                "Low ($)": min_p,
                "High ($)": max_p,
                "Sales": int(cnt) if cnt is not None else None,
            })
            key_norm = str(grade_label).lower().replace(" ", "")
            best_ref = avg_p if avg_p is not None else latest_p
            if best_ref is not None and best_ref > 0:
                if key_norm in ("10", "psa10"):
                    psa10_est = best_ref
                elif key_norm in ("9", "psa9"):
                    psa9_est = best_ref
                elif key_norm in ("raw", "ungraded"):
                    raw_est = best_ref

    if isinstance(price_source, dict):
        for k, v in price_source.items():
            handle_price_entry(k, v)
    elif isinstance(price_source, list):
        for entry in price_source:
            if isinstance(entry, dict):
                handle_price_entry(entry.get("grade", ""), entry)

    sample_certs = []
    recent_sales = payload.get("items") or payload.get("recentSales") or payload.get("sales") or []
    if isinstance(recent_sales, list):
        for s in recent_sales:
            if not isinstance(s, dict):
                continue
            cert = first_not_none(s.get("certNumber"), s.get("cert"), s.get("certificateNumber"))
            if cert:
                grader = s.get("gradingCompany") or s.get("grader") or "PSA"
                lbl = f"{cert} ({grader} {s.get('grade', '')})".strip()
                if lbl not in sample_certs:
                    sample_certs.append(lbl)

    return {
        "matched_title": matched_title,
        "matched_spec_id": matched_spec_id,
        "heading_id": heading_id,
        "gem_rate": round(gem_rate, 1) if gem_rate is not None else None,
        "pop_10": int(pop_10) if pop_10 is not None else None,
        "pop_9": int(pop_9) if pop_9 is not None else None,
        "total_pop": int(total_pop) if total_pop is not None else None,
        "price_rows": price_rows,
        "psa10_est": psa10_est,
        "psa9_est": psa9_est,
        "raw_est": raw_est,
        "sample_certs": sample_certs[:10],
    }

def parse_price_guide_pop(raw_details):
    """Defensively extracts matched card info, specId, and PSA pop from /v1/items/details?priceGuide=true."""
    payload = raw_details.get("data", raw_details) if isinstance(raw_details, dict) else {}
    if not isinstance(payload, dict):
        return None
    pg = payload.get("priceGuide")
    if not isinstance(pg, dict):
        return None

    spec_id = str(first_not_none(pg.get("psaSpecId"), pg.get("specId"), "")).strip()
    card_desc = str(first_not_none(pg.get("description"), pg.get("cardDescription"), pg.get("title"), "")).strip()

    psa_pop_obj = None
    pop_root = pg.get("population") or pg.get("populations") or {}
    if isinstance(pop_root, dict):
        psa_pop_obj = pop_root.get("psa") or pop_root.get("PSA") or pop_root

    pop_10 = None
    pop_9 = None
    total_pop = None
    if isinstance(psa_pop_obj, dict):
        total_pop = clean_float(first_not_none(psa_pop_obj.get("total"), psa_pop_obj.get("totalGraded")))
        grades = psa_pop_obj.get("grades") or psa_pop_obj.get("byGrade") or psa_pop_obj
        if isinstance(grades, dict):
            pop_10 = clean_float(first_not_none(grades.get("10"), grades.get("psa10"), grades.get("PSA 10")))
            pop_9 = clean_float(first_not_none(grades.get("9"), grades.get("psa9"), grades.get("PSA 9")))
        elif isinstance(grades, list):
            for entry in grades:
                if not isinstance(entry, dict):
                    continue
                g_lbl = str(entry.get("grade", "")).lower().replace("psa", "").strip()
                cnt = clean_float(first_not_none(entry.get("count"), entry.get("pop"), entry.get("population")))
                if g_lbl == "10":
                    pop_10 = cnt
                elif g_lbl == "9":
                    pop_9 = cnt
        if total_pop is None and isinstance(grades, list):
            nums = [clean_float(first_not_none(e.get("count"), e.get("pop"))) for e in grades if isinstance(e, dict)]
            nums = [x for x in nums if x is not None]
            if nums:
                total_pop = sum(nums)

    gem_rate = None
    if pop_10 is not None and total_pop is not None and total_pop > 0:
        gem_rate = round((pop_10 / total_pop) * 100.0, 1)

    return {
        "spec_id": spec_id,
        "description": card_desc,
        "pop_10": int(pop_10) if pop_10 is not None else None,
        "pop_9": int(pop_9) if pop_9 is not None else None,
        "total_pop": int(total_pop) if total_pop is not None else None,
        "gem_rate": gem_rate,
    }

def parse_alt_sales(raw_alt, include_gem_rate=False):
    """Parses /v1/alt/sales into a historical DataFrame plus Alt Value and optional pop/gem rate (raw mode only)."""
    payload = raw_alt.get("data", raw_alt) if isinstance(raw_alt, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    sales_list = payload.get("sales") or payload.get("items") or payload.get("results") or []
    rows = []
    if isinstance(sales_list, list):
        for s in sales_list:
            if not isinstance(s, dict):
                continue
            price = clean_float(first_not_none(s.get("price"), s.get("soldPrice"), s.get("priceUsd"), s.get("amount")))
            dt = parse_iso_date(first_not_none(s.get("soldDate"), s.get("date"), s.get("saleDate"), s.get("endedAt")))
            if price is not None and price > 0 and dt is not None:
                rows.append({
                    "Date": dt.date(),
                    "Price ($)": round(price, 2),
                    "Venue": str(first_not_none(s.get("venue"), s.get("marketplace"), "Alt")).upper(),
                    "Sale Type": str(first_not_none(s.get("saleType"), s.get("type"), "")),
                    "Title": str(first_not_none(s.get("title"), s.get("description"), "")),
                })
    df = pd.DataFrame(rows).sort_values("Date") if rows else pd.DataFrame()

    av_obj = payload.get("altValue") or payload.get("valuation") or {}
    alt_val = clean_float(av_obj.get("value") if isinstance(av_obj, dict) else av_obj)

    pop_info = {}
    if include_gem_rate:
        pop_obj = payload.get("population") or {}
        if isinstance(pop_obj, dict):
            pop_10 = clean_float(first_not_none(pop_obj.get("10"), pop_obj.get("psa10"), pop_obj.get("atGrade")))
            tot = clean_float(first_not_none(pop_obj.get("total"), pop_obj.get("totalGraded")))
            gr = round((pop_10 / tot) * 100.0, 1) if (pop_10 is not None and tot and tot > 0) else None
            pop_info = {"pop_10": int(pop_10) if pop_10 is not None else None,
                        "total_pop": int(tot) if tot is not None else None,
                        "gem_rate": gr}

    return df, alt_val, pop_info

def parse_research_rows(raw_res_list, apply_filter, sr):
    """Combines 1 or more /v1/research/sold pages into a DataFrame + page-1 totals."""
    hist_rows = []
    totals = None
    has_next = False
    for page_idx, raw_res in enumerate(raw_res_list):
        if not isinstance(raw_res, dict):
            continue
        res_payload = raw_res.get("data", raw_res)
        if not isinstance(res_payload, dict):
            continue
        if page_idx == 0:
            totals = res_payload.get("totals")
        has_next = bool(res_payload.get("hasNextPage", False))
        res_items = res_payload.get("items") or res_payload.get("results") or res_payload.get("sales") or []
        for it in res_items:
            title = it.get("title", "")
            if apply_filter and not matches_card_filter(
                title, sr["card_condition"], sr["target_grade"],
                sr["parallel_mode"], sr["specific_parallel"],
                sr["exclude_keywords"], sr["exclude_numbered"],
                player=sr["player_name"], card_set=sr["set_name"], card_num=sr["card_number"]
            ):
                continue
            price, p_src = extract_comp_price(it)
            dt = parse_iso_date(first_not_none(it.get("endedAt"), it.get("soldDate"), it.get("lastSoldDate"), it.get("date")))
            if price > 0 and dt:
                hist_rows.append({
                    "Date": dt.date(),
                    "Price ($)": round(price, 2),
                    "Venue": "EBAY",
                    "Sale Type": p_src,
                    "Title": title,
                })
    df = pd.DataFrame(hist_rows).sort_values("Date") if hist_rows else pd.DataFrame()
    return df, totals, has_next

def parse_total_cost(item, fallback_ship):
    price = clean_float(item.get("price", {}).get("value"), 0.0)
    ship_opts = item.get("shippingOptions", [])
    if ship_opts and "shippingCost" in ship_opts[0]:
        shipping = clean_float(ship_opts[0]["shippingCost"].get("value"), fallback_ship)
    else:
        shipping = fallback_ship
    return price, shipping, price + shipping

def days_since_listed(creation_date_str):
    dt = parse_iso_date(creation_date_str)
    if not dt:
        return None
    return (datetime.now(timezone.utc) - dt).days

def parse_auction_timing(end_date_str):
    dt_utc = parse_iso_date(end_date_str)
    if not dt_utc:
        return None, "N/A", "N/A", False
    now_utc = datetime.now(timezone.utc)
    delta_secs = (dt_utc - now_utc).total_seconds()
    hours_left = delta_secs / 3600.0
    if delta_secs <= 0:
        time_left_str = "Ended"
    else:
        hrs, mins = divmod(int(delta_secs // 60), 60)
        time_left_str = f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m"
    dt_et = dt_utc.astimezone(EASTERN_TZ)
    return hours_left, time_left_str, dt_et.strftime("%b %d, %I:%M %p ET"), (2 <= dt_et.hour < 7)

# =====================================================================
# --- 1. Main Workflow Selector (Enforces 3 Modes & Gem Rate Rule) ---
# =====================================================================
search_mode = st.radio(
    "What are you searching for?",
    [MODE_FLIP_GRADED, MODE_RAW_PSA, MODE_PC],
    horizontal=True,
    help="Gem Rate and PSA grading EV are ONLY available when searching a Raw (Ungraded) card."
)

target_grade = ""
pc_max_budget = 0.0

cond_col1, cond_col2 = st.columns([1.8, 2.2])
if search_mode == MODE_FLIP_GRADED:
    card_condition = "Graded"
    with cond_col1:
        grade_choice = st.selectbox(
            "Target Slab Grade to Flip",
            ["PSA 10", "PSA 9", "PSA 8", "BGS 9.5", "BGS 9", "SGC 10", "SGC 9.5", "CGC 10", "Custom..."],
            index=0
        )
    if grade_choice == "Custom...":
        with cond_col2:
            target_grade = st.text_input("Custom Grade", placeholder="e.g., PSA 7, BGS 10, TAG 10").strip()
    else:
        target_grade = grade_choice
        with cond_col2:
            st.info("Graded Flip Mode active — **Gem Rate is disabled** for graded searches.")
elif search_mode == MODE_RAW_PSA:
    card_condition = "Raw (Ungraded)"
    with cond_col1:
        st.success("Raw-to-PSA Mode active — **Gem Rate & PSA Tier Turnaround Optimizer enabled**.")
    with cond_col2:
        psa_sub_size = st.number_input(
            "Planned PSA Submission Size (Cards)", min_value=1, max_value=100, value=15, step=1,
            help="Used to spread PSA domestic return postage across cards. Bulk requires 15+ cards."
        )
else:
    # MODE_PC
    with cond_col1:
        card_condition = st.radio("Condition for Your Collection", ["Graded", "Raw (Ungraded)"], horizontal=True)
    with cond_col2:
        if card_condition == "Graded":
            g_a, g_b = st.columns(2)
            with g_a:
                grade_choice = st.selectbox(
                    "Target Grade",
                    ["PSA 10", "PSA 9", "PSA 8", "BGS 9.5", "BGS 9", "SGC 10", "SGC 9.5", "CGC 10", "Custom..."],
                    index=0
                )
            target_grade = st.text_input("Custom Grade", placeholder="e.g., PSA 7").strip() if grade_choice == "Custom..." else grade_choice
            with g_b:
                pc_max_budget = st.number_input("Optional PC Max Budget ($)", min_value=0.0, value=0.0, step=5.0)
        else:
            pc_max_budget = st.number_input("Optional PC Max Budget ($)", min_value=0.0, value=0.0, step=5.0)

active_fallback_ship = default_slab_shipping if card_condition == "Graded" else default_raw_shipping

# --- Card Search Inputs ---
col1, col2, col3, col4 = st.columns([2, 2, 1.3, 1.7])
with col1:
    player_name = st.text_input("Player Name", placeholder="e.g., Joe Burrow")
with col2:
    set_name = st.text_input("Set Name", placeholder="e.g., 2020 Prizm")
with col3:
    card_number = st.text_input("Card # (Optional)", placeholder="e.g., 307 or BCP-50")
with col4:
    parallel_mode = st.selectbox(
        "Parallel / Variation Filter", ["Base Only", "Specific Parallel", "All Parallels"], index=0
    )

specific_parallel = ""
if parallel_mode == "Specific Parallel":
    specific_parallel = st.text_input("Target Parallel Keyword", placeholder="e.g., Silver, Mojo, Blue Refractor, Lazer")

if parallel_mode in ("Base Only", "Specific Parallel"):
    with st.expander("🛠️ Parallel Exclusion Keywords (Customize)", expanded=(parallel_mode == "Specific Parallel")):
        default_excl = DEFAULT_BASE_EXCLUDES if parallel_mode == "Base Only" else "auto, autograph, printing plate"
        exclude_keywords = st.text_area(
            "Exclude listings containing any of these words (comma-separated):",
            value=default_excl, height=70
        )
        exclude_numbered = st.checkbox("Exclude serial-numbered cards (e.g., /499, /99, /25)", value=True)
else:
    exclude_keywords = ""
    exclude_numbered = False

c_comp1, c_comp2 = st.columns([3, 2])
with c_comp1:
    comps_input = st.text_input(
        f"Manual Sold Comps Override (Optional, up to last {MAX_COMPS} sales, comma-separated $)",
        placeholder="Auto-filled via CompSniper when key is set"
    )
with c_comp2:
    manual_sold_30d = st.number_input("Manual 30-Day Sold Volume (Auto-updated w/ CompSniper)", min_value=0, value=10, step=1)

fetch_watchers = st.checkbox(
    "Fetch Watcher Counts for Flagged Deals (uses 1 extra eBay API call per deal)", value=True
)

# --- Main Scan Button (1 CompSniper Credit) ---
if st.button("Scan eBay Market (1 CompSniper Credit)", type="primary"):
    if not EBAY_APP_ID or not EBAY_CERT_ID:
        st.error("Please enter your eBay App ID and Cert ID in the sidebar.")
    elif not player_name or not set_name:
        st.warning("Please enter both a Player Name and Set Name.")
    elif card_condition == "Graded" and not target_grade:
        st.warning("Please enter a Custom Grade (or pick one from the dropdown).")
    elif parallel_mode == "Specific Parallel" and not specific_parallel.strip():
        st.warning("Please enter a Target Parallel Keyword (or switch to Base Only).")
    else:
        base_query = build_search_query(
            player_name, set_name, card_condition, target_grade,
            parallel_mode, specific_parallel, exclude_keywords, card_num=card_number
        )
        condition_label = target_grade if card_condition == "Graded" else "Raw (Ungraded)"

        comp_records = []
        raw_scrape_json = None
        sold_30d_count = manual_sold_30d
        p25, p75 = None, None
        scrape_warning = None

        if COMPSNIPER_API_KEY and not comps_input.strip():
            try:
                with st.spinner(f"Pulling last {MAX_COMPS} comps & accepted Best Offers from CompSniper..."):
                    raw_scrape_json = fetch_compsniper_scrape_cached(COMPSNIPER_API_KEY, base_query)
                    comp_records, auto_sold_30d, p25, p75 = parse_compsniper_scrape(
                        raw_scrape_json, active_fallback_ship,
                        card_condition, target_grade, parallel_mode, specific_parallel,
                        exclude_keywords, exclude_numbered,
                        player=player_name, card_set=set_name, card_num=card_number, max_comps=MAX_COMPS
                    )
                    if auto_sold_30d > 0:
                        sold_30d_count = auto_sold_30d
            except Exception as e:
                scrape_warning = f"CompSniper lookup failed ({e}). Falling back to manual comps if entered."
        elif comps_input.strip():
            try:
                manual_vals = [float(x.strip().replace("$", "")) for x in comps_input.split(",") if x.strip()][:MAX_COMPS]
                for idx, val in enumerate(manual_vals, start=1):
                    comp_records.append({
                        "Date": "Manual", "Title": f"Manual Comp #{idx}", "Price Source": "Manual",
                        "Sold Price ($)": round(val, 2), "Shipping ($)": 0.00, "Total ($)": round(val, 2), "URL": None,
                    })
            except ValueError:
                st.error("Invalid format in Manual Sold Comps. Use numbers separated by commas.")
                st.stop()

        initial_df_rows = []
        if len(comp_records) >= 3:
            sorted_idx = sorted(range(len(comp_records)), key=lambda i: comp_records[i]["Total ($)"])
            low_idx, high_idx = sorted_idx[0], sorted_idx[-1]
            for i, c in enumerate(comp_records):
                if i == low_idx:
                    inc, note = False, "Auto-Drop: Low"
                elif i == high_idx:
                    inc, note = False, "Auto-Drop: High"
                else:
                    inc, note = True, "Included"
                initial_df_rows.append({"Include": inc, "Trim Note": note, **c})
        else:
            for c in comp_records:
                initial_df_rows.append({"Include": True, "Trim Note": "Included (need 3+)", **c})

        try:
            with st.spinner("Scanning live eBay listings, 24h auctions, cross-grades & broad titles..."):
                token = get_ebay_oauth_token(EBAY_APP_ID, EBAY_CERT_ID)

                bin_data = search_browse_api(
                    token, base_query, filter_str="buyingOptions:{FIXED_PRICE}", sort="newlyListed", limit=100
                )
                raw_bin_items = bin_data.get("itemSummaries", [])
                bin_items = [
                    it for it in raw_bin_items
                    if matches_card_filter(
                        it.get("title", ""), card_condition, target_grade, parallel_mode, specific_parallel,
                        exclude_keywords, exclude_numbered,
                        player=player_name, card_set=set_name, card_num=card_number
                    )
                ]
                total_active = len(bin_items) if len(raw_bin_items) < 100 else bin_data.get("total", len(bin_items))

                watch_map = {}
                if fetch_watchers:
                    for it in bin_items:
                        buying_opts = it.get("buyingOptions", [])
                        age_days = days_since_listed(it.get("itemCreationDate"))
                        is_stale_bo = ("BEST_OFFER" in buying_opts) and (age_days is not None and age_days >= stale_days_threshold)
                        fb_score = it.get("seller", {}).get("feedbackScore", 9999)
                        if is_stale_bo or fb_score <= casual_seller_max_fb:
                            watch_map[it["itemId"]] = get_item_watch_count(token, it["itemId"])

                now_utc = datetime.now(timezone.utc)
                max_auc_hours = max(24, int(auction_hours_left))
                end_window = (now_utc + timedelta(hours=max_auc_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
                auc_data = search_browse_api(
                    token, base_query, filter_str=f"buyingOptions:{{AUCTION}},itemEndDate:[..{end_window}]",
                    sort="endingSoonest", limit=100
                )
                all_auc_items = [
                    it for it in auc_data.get("itemSummaries", [])
                    if matches_card_filter(
                        it.get("title", ""), card_condition, target_grade, parallel_mode, specific_parallel,
                        exclude_keywords, exclude_numbered,
                        player=player_name, card_set=set_name, card_num=card_number
                    )
                ]

                if search_mode == MODE_RAW_PSA:
                    benchmark_targets = [("Graded", "PSA 10"), ("Graded", "PSA 9"), ("Graded", "PSA 8")]
                elif search_mode == MODE_FLIP_GRADED:
                    benchmark_targets = [("Graded", "PSA 10"), ("Graded", "PSA 9"), ("Graded", "BGS 9.5"), ("Graded", "SGC 10")]
                else:
                    benchmark_targets = [("Graded", "PSA 10"), ("Graded", "PSA 9"), ("Graded", "SGC 10"), ("Raw (Ungraded)", "")]

                cross_grade_items = []
                for b_cond, b_grade in benchmark_targets:
                    if b_cond == card_condition and b_grade.lower() == target_grade.lower():
                        continue
                    b_query = build_search_query(
                        player_name, set_name, b_cond, b_grade, parallel_mode, specific_parallel,
                        exclude_keywords, card_num=card_number
                    )
                    b_data = search_browse_api(
                        token, b_query, filter_str="buyingOptions:{FIXED_PRICE}", sort="price", limit=15
                    )
                    b_items = [
                        it for it in b_data.get("itemSummaries", [])
                        if matches_card_filter(
                            it.get("title", ""), b_cond, b_grade, parallel_mode, specific_parallel,
                            exclude_keywords, exclude_numbered,
                            player=player_name, card_set=set_name, card_num=card_number
                        )
                    ]
                    if b_items:
                        cross_grade_items.append({
                            "cond": b_cond, "grade": b_grade,
                            "label": b_grade if b_cond == "Graded" else "Raw (Ungraded)",
                            "ship": default_slab_shipping if b_cond == "Graded" else default_raw_shipping,
                            "item": b_items[0],
                        })

                last_name = player_name.strip().split()[-1]
                broad_query = build_search_query(
                    last_name, "", card_condition, target_grade, parallel_mode, specific_parallel,
                    exclude_keywords, card_num=card_number
                )
                broad_data = search_browse_api(
                    token, broad_query, filter_str="buyingOptions:{FIXED_PRICE}", sort="newlyListed", limit=50
                )
                set_tokens = [t for t in set_name.lower().split() if not t.isdigit()]
                set_keyword = set_tokens[0] if set_tokens else set_name.lower().split()[0]
                broad_items = [
                    it for it in broad_data.get("itemSummaries", [])
                    if matches_card_filter(
                        it.get("title", ""), card_condition, target_grade, parallel_mode, specific_parallel,
                        exclude_keywords, exclude_numbered,
                        player=player_name, card_set=set_name, card_num=card_number
                    ) and (set_keyword not in it.get("title", "").lower() or len(it.get("title", "")) < 40)
                ]

                for k in ("price_guide_data", "psa_search_data", "psa_card_data", "alt_sales_data", "research_data", "research_pages"):
                    st.session_state[k] = None

                st.session_state["scan_results"] = {
                    "scan_id": uuid.uuid4().hex[:8],
                    "search_mode": search_mode,
                    "player_name": player_name.strip(),
                    "set_name": set_name.strip(),
                    "card_number": card_number.strip(),
                    "card_condition": card_condition,
                    "target_grade": target_grade,
                    "condition_label": condition_label,
                    "parallel_mode": parallel_mode,
                    "specific_parallel": specific_parallel.strip(),
                    "exclude_keywords": exclude_keywords,
                    "exclude_numbered": exclude_numbered,
                    "base_query": base_query,
                    "active_fallback_ship": active_fallback_ship,
                    "sold_30d_count": sold_30d_count,
                    "total_active": total_active,
                    "p25": p25, "p75": p75,
                    "comp_rows": initial_df_rows,
                    "raw_scrape_json": raw_scrape_json,
                    "scrape_warning": scrape_warning,
                    "bin_items": bin_items,
                    "watch_map": watch_map,
                    "all_auc_items": all_auc_items,
                    "cross_grade_items": cross_grade_items,
                    "broad_items": broad_items,
                    "default_psa_query": build_default_psa_query(set_name, player_name, card_number, specific_parallel),
                    "default_research_kw": build_research_keyword(
                        player_name, set_name, card_number, card_condition, target_grade, parallel_mode, specific_parallel
                    ),
                    "default_alt_kw": " ".join(
                        p for p in [set_name.strip(), player_name.strip(), card_number.strip().lstrip("#"), specific_parallel.strip()] if p
                    ),
                    "psa_sub_size": psa_sub_size if search_mode == MODE_RAW_PSA else 1,
                    "pc_max_budget": pc_max_budget,
                }
        except Exception as e:
            st.error(f"Scan Error: {e}")

# =====================================================================
# --- 2. Persistent Scan Dashboard ---
# =====================================================================
sr = st.session_state.get("scan_results")
if sr:
    active_mode = sr["search_mode"]
    # STRICT RULE: Gem Rate is ONLY enabled when BOTH active mode and card condition are Raw (Ungraded)
    is_raw_card = (sr["card_condition"] == "Raw (Ungraded)") and (card_condition == "Raw (Ungraded)")
    allow_gem_rate = is_raw_card and (active_mode in (MODE_RAW_PSA, MODE_PC))

    st.divider()
    if active_mode != search_mode:
        st.warning(f"Showing last scan from **{active_mode}**. Click **Scan eBay Market** to refresh for **{search_mode}**.")
    st.caption(f"Mode: **{active_mode}** | Condition: **{sr['condition_label']}** | Query: `{sr['base_query']}`")
    if sr["scrape_warning"]:
        st.warning(sr["scrape_warning"])

    # --- Interactive Last 10 Sold Comps Review Table ---
    comp_rows = sr["comp_rows"]
    st.subheader(f"🧾 Sold Comps Review & Checkboxes (Last {len(comp_rows)} Found — Uncheck Bad Comps)")

    avg_total_comp = 0.0
    avg_item_comp = 0.0
    median_total_comp = 0.0
    included_count = 0

    if comp_rows:
        base_comp_df = pd.DataFrame(comp_rows)[
            ["Include", "Trim Note", "Date", "Price Source", "Title", "Sold Price ($)", "Shipping ($)", "Total ($)", "URL"]
        ]
        edited_df = st.data_editor(
            base_comp_df,
            key=f"comp_editor_{sr['scan_id']}",
            column_config={
                "Include": st.column_config.CheckboxColumn("Include?", default=True),
                "Sold Price ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Shipping ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Total ($)": st.column_config.NumberColumn(format="$%.2f"),
                "URL": st.column_config.LinkColumn("eBay Link", display_text="View Sold"),
            },
            disabled=["Trim Note", "Date", "Price Source", "Title", "Sold Price ($)", "Shipping ($)", "Total ($)", "URL"],
            hide_index=True,
            use_container_width=True
        )
        included_df = edited_df[edited_df["Include"].fillna(False)]
        included_count = len(included_df)
        if included_count > 0:
            avg_total_comp = float(included_df["Total ($)"].mean())
            avg_item_comp = float(included_df["Sold Price ($)"].mean())
            median_total_comp = float(included_df["Total ($)"].median())

        if sr["raw_scrape_json"] is not None:
            with st.expander("🔧 Raw CompSniper /v1/scrape JSON (Debug)"):
                st.json(sr["raw_scrape_json"])
    else:
        st.info("No matching sold comps found. Paste manual comps above or adjust your exclusion keywords.")

    # Pre-check any cached PSA/PriceGuide/Alt data (ONLY if allow_gem_rate is True!)
    parsed_psa = parse_psa_card_summary(st.session_state["psa_card_data"]) if (allow_gem_rate and st.session_state.get("psa_card_data")) else None
    parsed_pg = parse_price_guide_pop(st.session_state["price_guide_data"]) if (allow_gem_rate and st.session_state.get("price_guide_data")) else None

    target_buy_discount = avg_total_comp * (1 - discount_pct / 100.0) if avg_total_comp > 0 else 0.0
    max_buy_margin = calc_max_buy_for_margin(
        avg_item_comp, target_margin_pct, is_store=is_ebay_store, promoted_pct=promoted_pct
    )
    str_pct = (sr["sold_30d_count"] / sr["total_active"] * 100) if sr["total_active"] > 0 else 0.0

    volatility_text = "N/A"
    if sr["p25"] is not None and sr["p75"] is not None and avg_total_comp > 0:
        spread_pct = ((sr["p75"] - sr["p25"]) / (2 * avg_total_comp)) * 100
        volatility_text = f"±{spread_pct:.1f}% (p25 ${sr['p25']:.0f} – p75 ${sr['p75']:.0f})"

    # Mode-Specific KPI Row
    if active_mode == MODE_FLIP_GRADED:
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Avg Comp (All-In)", f"${avg_total_comp:.2f}" if avg_total_comp else "Not Set",
                  f"{included_count} of {len(comp_rows)} checked | Item ${avg_item_comp:.2f}" if comp_rows else None)
        m2.metric("Median Comp", f"${median_total_comp:.2f}" if median_total_comp else "Not Set")
        m3.metric(f"Max Buy ({target_margin_pct}% Net Margin)", f"${max_buy_margin:.2f}" if avg_item_comp else "Not Set",
                  f"Discount target: ${target_buy_discount:.2f}" if target_buy_discount else None)
        m4.metric("Sell-Through Rate", f"{str_pct:.1f}%", f"{sr['sold_30d_count']} sold / {sr['total_active']} active")
        m5.metric("Market Spread", volatility_text)
        if avg_item_comp > 0:
            fvf_ex, ord_ex, promo_ex = calc_ebay_fees(avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct)
            st.caption(
                f"Est. selling fees at ${avg_item_comp:.2f} resale: FVF **${fvf_ex:.2f}** + Order **${ord_ex:.2f}** "
                f"+ Promoted ({promoted_pct:.1f}%) **${promo_ex:.2f}** = **${fvf_ex + ord_ex + promo_ex:.2f}**"
            )
    elif active_mode == MODE_RAW_PSA:
        gem_kpi = None
        if allow_gem_rate:
            gem_kpi = first_not_none(
                parsed_psa["gem_rate"] if parsed_psa else None,
                parsed_pg["gem_rate"] if parsed_pg else None,
            )
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Raw Avg Comp (All-In)", f"${avg_total_comp:.2f}" if avg_total_comp else "Not Set",
                  f"{included_count} of {len(comp_rows)} checked" if comp_rows else None)
        m2.metric("Raw Median", f"${median_total_comp:.2f}" if median_total_comp else "Not Set")
        m3.metric("PSA 10 Gem Rate", f"{gem_kpi:.1f}%" if gem_kpi is not None else "Pull in Tab 6",
                  "Available (Raw Search)")
        m4.metric("Sell-Through Rate", f"{str_pct:.1f}%", f"{sr['sold_30d_count']} sold / {sr['total_active']} active")
        m5.metric("Market Spread", volatility_text)
    else:
        # MODE_PC
        pc_cap = sr["pc_max_budget"] if sr["pc_max_budget"] > 0 else target_buy_discount
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Recent Avg (All-In)", f"${avg_total_comp:.2f}" if avg_total_comp else "Not Set",
                  f"{included_count} of {len(comp_rows)} checked" if comp_rows else None)
        m2.metric("Recent Median", f"${median_total_comp:.2f}" if median_total_comp else "Not Set")
        m3.metric("PC Target Buy", f"${pc_cap:.2f}" if pc_cap else "Not Set",
                  "Your max budget" if sr["pc_max_budget"] > 0 else f"{discount_pct}% below avg")
        m4.metric("Active Supply / 30d Sold", f"{sr['total_active']} active", f"{sr['sold_30d_count']} sold (30d)")

    # Helper to format Buy It Now & Auction profitability / PC metrics
    def compute_row_eval(total_cost):
        if active_mode == MODE_PC:
            pct_vs_comp = round(((total_cost - avg_total_comp) / avg_total_comp) * 100.0, 1) if avg_total_comp > 0 else None
            pc_cap = sr["pc_max_budget"] if sr["pc_max_budget"] > 0 else target_buy_discount
            return pct_vs_comp, (pc_cap > 0 and total_cost <= pc_cap)
        net_p, net_m, _ = calc_flip_metrics(total_cost, avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct)
        return net_p, net_m

    # Dynamic Tab 6 label based on mode & Raw/Graded rule
    if active_mode == MODE_RAW_PSA:
        tab6_label = "💎 Gem Rate, Pop & PSA Tier Optimizer"
    elif active_mode == MODE_PC and allow_gem_rate:
        tab6_label = "📊 Gem Rate, Pop & Seasonality"
    elif active_mode == MODE_PC:
        tab6_label = "📈 Price History & Best Month to Buy"
    else:
        tab6_label = "📈 Price History & High/Low"

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "🎯 Buy It Now & Best Offers",
        "⏳ Auctions Ending in 24h",
        "⏰ Off-Peak / Low-Bid Auctions",
        "⚖️ Cross-Grade Spreads" if active_mode != MODE_RAW_PSA else "⚖️ Live Graded Benchmarks",
        "🔍 Broad / Missing Specifics",
        tab6_label,
    ])

    # Pre-fetch highest/lowest raw-to-PSA info for Tab 1/2 context if Raw PSA mode
    active_raw_psa_exit_10 = parsed_psa["psa10_est"] if (parsed_psa and parsed_psa["psa10_est"]) else 0.0
    active_raw_psa_exit_9 = parsed_psa["psa9_est"] if (parsed_psa and parsed_psa["psa9_est"]) else 0.0
    if active_mode == MODE_RAW_PSA and (active_raw_psa_exit_10 == 0.0 or active_raw_psa_exit_9 == 0.0):
        for entry in sr["cross_grade_items"]:
            _, _, l_tot = parse_total_cost(entry["item"], entry["ship"])
            if entry["grade"] == "PSA 10" and active_raw_psa_exit_10 == 0.0:
                active_raw_psa_exit_10 = l_tot
            elif entry["grade"] == "PSA 9" and active_raw_psa_exit_9 == 0.0:
                active_raw_psa_exit_9 = l_tot

    # --- TAB 1: BIN ---
    with tab1:
        rows = []
        for item in sr["bin_items"]:
            _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
            buying_opts = item.get("buyingOptions", [])
            has_bo = "BEST_OFFER" in buying_opts
            age_days = days_since_listed(item.get("itemCreationDate"))
            is_stale_bo = has_bo and (age_days is not None and age_days >= stale_days_threshold)
            fb_score = item.get("seller", {}).get("feedbackScore", 9999)
            is_casual = fb_score <= casual_seller_max_fb
            watchers = sr["watch_map"].get(item["itemId"], "—")

            flags = []
            if active_mode == MODE_PC:
                pct_vs_comp, under_pc = compute_row_eval(total)
                if under_pc:
                    flags.append("🎯 Within PC Target")
                if is_stale_bo:
                    flags.append("📉 Negotiation Target (Stale BO)")
                if is_casual:
                    flags.append("👤 Casual Seller")
                rows.append({
                    "Signals": " | ".join(flags) if flags else "Standard",
                    "Title": item.get("title", ""),
                    "Price + Ship ($)": round(total, 2),
                    "vs Avg Comp (%)": pct_vs_comp,
                    "Best Offer": "✅" if has_bo else "❌",
                    "Days Listed": age_days if age_days is not None else "N/A",
                    "Watchers": watchers,
                    "Seller FB": fb_score,
                    "URL": item.get("itemWebUrl", "")
                })
            elif active_mode == MODE_RAW_PSA:
                if target_buy_discount > 0 and total <= target_buy_discount:
                    flags.append("🔥 Under Raw Comp")
                if is_stale_bo:
                    flags.append("📉 Stale Best Offer")
                if is_casual:
                    flags.append("👤 Casual Seller")
                est_ev_note = None
                gem_val = first_not_none(
                    parsed_psa["gem_rate"] if parsed_psa else None,
                    parsed_pg["gem_rate"] if parsed_pg else None,
                )
                if gem_val is not None and active_raw_psa_exit_10 > 0:
                    tier_def = PSA_TIER_MAP["Bulk" if sr["psa_sub_size"] >= 15 else "Value"]
                    r_ship, _, _ = calc_psa_return_ship_per_card(sr["psa_sub_size"], active_raw_psa_exit_10)
                    _, ev_prof, _, _ = calc_psa_ev_for_exit(
                        total, tier_def["price"] + r_ship, gem_val,
                        active_raw_psa_exit_10, active_raw_psa_exit_9,
                        is_ebay_store, promoted_pct
                    )
                    est_ev_note = ev_prof
                    if ev_prof > 0:
                        flags.insert(0, f"💎 +${ev_prof:.0f} EV ({tier_def['name']})")
                rows.append({
                    "Signals": " | ".join(flags) if flags else "Standard",
                    "Title": item.get("title", ""),
                    "Raw + Ship ($)": round(total, 2),
                    "Quick EV Profit ($)": est_ev_note,
                    "Best Offer": "✅" if has_bo else "❌",
                    "Days Listed": age_days if age_days is not None else "N/A",
                    "Watchers": watchers,
                    "Seller FB": fb_score,
                    "URL": item.get("itemWebUrl", "")
                })
            else:
                net_profit, net_margin = compute_row_eval(total)
                if net_margin is not None and net_margin >= target_margin_pct:
                    flags.append(f"💎 {target_margin_pct}%+ Margin")
                elif target_buy_discount > 0 and total <= target_buy_discount:
                    flags.append("🔥 Under Target")
                if is_stale_bo:
                    flags.append("📉 Stale Best Offer")
                if is_casual:
                    flags.append("👤 Casual Seller")
                rows.append({
                    "Signals": " | ".join(flags) if flags else "Standard",
                    "Title": item.get("title", ""),
                    "Buy + Ship ($)": round(total, 2),
                    "Net Profit ($)": net_profit,
                    "Net Margin (%)": net_margin,
                    "Best Offer": "✅" if has_bo else "❌",
                    "Days Listed": age_days if age_days is not None else "N/A",
                    "Watchers": watchers,
                    "Seller FB": fb_score,
                    "URL": item.get("itemWebUrl", "")
                })

        if rows:
            sort_col = "Price + Ship ($)" if active_mode == MODE_PC else ("Raw + Ship ($)" if active_mode == MODE_RAW_PSA else "Buy + Ship ($)")
            st.dataframe(
                pd.DataFrame(rows).sort_values(by=sort_col),
                column_config={
                    sort_col: st.column_config.NumberColumn(format="$%.2f"),
                    "Net Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Quick EV Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "vs Avg Comp (%)": st.column_config.NumberColumn(format="%+.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Listing"),
                },
                hide_index=True,
                use_container_width=True
            )
            if active_mode == MODE_RAW_PSA:
                st.caption("Quick EV Profit uses Bulk ($31.99) if 15+ cards or Value ($39.99) otherwise + PSA return shipping. Open **Tab 6** to compare every PSA tier with seasonal turnaround pricing.")
        else:
            st.info(f"No active {sr['condition_label']} Buy It Now listings found.")

    # --- TAB 2: Auctions Ending in 24h ---
    with tab2:
        auc_24h_rows = []
        for item in sr["all_auc_items"]:
            hrs_left, time_left_str, et_str, off_peak = parse_auction_timing(item.get("itemEndDate", ""))
            if hrs_left is not None and 0 <= hrs_left <= 24:
                _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
                bids = item.get("bidCount", 0)
                pct_of_comp = round((total / avg_total_comp) * 100, 1) if avg_total_comp > 0 else None
                auc_flags = []
                if off_peak:
                    auc_flags.append("🌙 Off-Peak")
                if bids <= max_auction_bids:
                    auc_flags.append("👀 Low Bids")

                if active_mode == MODE_PC:
                    pct_vs_comp, under_pc = compute_row_eval(total)
                    if under_pc:
                        auc_flags.insert(0, "🎯 Within PC Target")
                    auc_24h_rows.append({
                        "Signals": " | ".join(auc_flags) if auc_flags else "Standard",
                        "Time Left": time_left_str,
                        "Title": item.get("title", ""),
                        "Bid + Ship ($)": round(total, 2),
                        "vs Avg Comp (%)": pct_vs_comp,
                        "Bids": bids, "Ends (ET)": et_str, "URL": item.get("itemWebUrl", "")
                    })
                elif active_mode == MODE_RAW_PSA:
                    if target_buy_discount > 0 and total <= target_buy_discount:
                        auc_flags.insert(0, "🔥 Under Raw Comp")
                    auc_24h_rows.append({
                        "Signals": " | ".join(auc_flags) if auc_flags else "Standard",
                        "Time Left": time_left_str,
                        "Title": item.get("title", ""),
                        "Bid + Ship ($)": round(total, 2),
                        "% of Raw Comp": pct_of_comp,
                        "Bids": bids, "Ends (ET)": et_str, "URL": item.get("itemWebUrl", "")
                    })
                else:
                    net_profit, net_margin = compute_row_eval(total)
                    if net_margin is not None and net_margin >= target_margin_pct:
                        auc_flags.insert(0, f"💎 {target_margin_pct}%+ Margin")
                    elif target_buy_discount > 0 and total <= target_buy_discount:
                        auc_flags.insert(0, "🔥 Under Target")
                    auc_24h_rows.append({
                        "Signals": " | ".join(auc_flags) if auc_flags else "Standard",
                        "Time Left": time_left_str,
                        "Title": item.get("title", ""),
                        "Bid + Ship ($)": round(total, 2),
                        "Est. Profit ($)": net_profit,
                        "Net Margin (%)": net_margin,
                        "% of Comp": pct_of_comp,
                        "Bids": bids, "Ends (ET)": et_str, "URL": item.get("itemWebUrl", "")
                    })

        if auc_24h_rows:
            st.dataframe(
                pd.DataFrame(auc_24h_rows),
                column_config={
                    "Bid + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "% of Comp": st.column_config.NumberColumn(format="%.1f%%"),
                    "% of Raw Comp": st.column_config.NumberColumn(format="%.1f%%"),
                    "vs Avg Comp (%)": st.column_config.NumberColumn(format="%+.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Auction"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No {sr['condition_label']} auctions ending within the next 24 hours.")

    # --- TAB 3: Off-Peak / Low-Bid Auctions ---
    with tab3:
        auc_rows = []
        for item in sr["all_auc_items"]:
            bids = item.get("bidCount", 0)
            hrs_left, time_left_str, et_str, off_peak = parse_auction_timing(item.get("itemEndDate", ""))
            if hrs_left is not None and 0 <= hrs_left <= auction_hours_left and bids <= max_auction_bids:
                _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
                row_d = {
                    "Off-Peak (2–7 AM ET)": "🌙 Yes" if off_peak else "No",
                    "Time Left": time_left_str,
                    "Title": item.get("title", ""),
                    "Bid + Ship ($)": round(total, 2),
                    "Bids": bids, "Ends (ET)": et_str, "URL": item.get("itemWebUrl", "")
                }
                if active_mode == MODE_FLIP_GRADED:
                    np_, nm_ = compute_row_eval(total)
                    row_d["Est. Profit ($)"] = np_
                    row_d["Net Margin (%)"] = nm_
                elif active_mode == MODE_PC:
                    row_d["vs Avg Comp (%)"] = compute_row_eval(total)[0]
                auc_rows.append(row_d)

        if auc_rows:
            st.dataframe(
                pd.DataFrame(auc_rows),
                column_config={
                    "Bid + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "vs Avg Comp (%)": st.column_config.NumberColumn(format="%+.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Auction"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No low-bid {sr['condition_label']} auctions ending within {auction_hours_left} hours.")

    # --- TAB 4: Cross-Grade Spreads ---
    with tab4:
        spread_rows = []
        for entry in sr["cross_grade_items"]:
            _, _, lowest_total = parse_total_cost(entry["item"], entry["ship"])
            if avg_total_comp > 0:
                diff = (lowest_total - avg_total_comp) if sr["card_condition"] == "Raw (Ungraded)" else (avg_total_comp - lowest_total)
                diff_display = round(diff, 2)
            else:
                diff_display = None
            spread_col = "Gross Spread vs Raw ($)" if sr["card_condition"] == "Raw (Ungraded)" else f"Diff vs {sr['condition_label']} ($)"
            spread_rows.append({
                "Condition / Grade": entry["label"],
                "Lowest BIN + Ship ($)": round(lowest_total, 2),
                spread_col: diff_display,
                "Top Listing": entry["item"].get("title", ""),
                "URL": entry["item"].get("itemWebUrl", "")
            })
        if spread_rows:
            st.dataframe(
                pd.DataFrame(spread_rows),
                column_config={
                    "Lowest BIN + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Listing"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info("No comparable cross-grade listings found.")

    # --- TAB 5: Broad / Missing Specifics ---
    with tab5:
        broad_rows = []
        for item in sr["broad_items"]:
            _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
            row_d = {
                "Title": item.get("title", ""),
                "Price + Ship ($)": round(total, 2),
                "Reason Flagged": "Missing Set Keyword / Short Title",
                "URL": item.get("itemWebUrl", "")
            }
            if active_mode == MODE_FLIP_GRADED:
                np_, nm_ = compute_row_eval(total)
                row_d["Est. Profit ($)"] = np_
                row_d["Net Margin (%)"] = nm_
            elif active_mode == MODE_PC:
                row_d["vs Avg Comp (%)"] = compute_row_eval(total)[0]
            broad_rows.append(row_d)

        if broad_rows:
            st.dataframe(
                pd.DataFrame(broad_rows),
                column_config={
                    "Price + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "vs Avg Comp (%)": st.column_config.NumberColumn(format="%+.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Listing"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No poorly titled {sr['condition_label']} listings flagged.")

    # --- TAB 6: Mode-Aware Deep Dive ---
    with tab6:
        # ---- SECTION A: Gem Rate & Pop Report (STRICTLY Raw Searches ONLY) ----
        if allow_gem_rate:
            st.markdown("### 💎 Gem Rate & PSA Population Report *(Raw Card Search Only)*")
            st.caption("Choose any **1-credit** lookup method below—each caches results locally so switching cards doesn't re-bill.")

            gr_tab_pg, gr_tab_set, gr_tab_cat = st.tabs([
                "1-Credit Auto (From Tab 1 Listing)",
                "Whole-Set Filter (Best for Prizm/Chrome)",
                "Catalog Search / Exact Spec ID"
            ])

            # Method 1: 1-credit eBay Price Guide from clean raw listing (no dropdown needed)
            with gr_tab_pg:
                if sr["bin_items"]:
                    listing_opts = {
                        f"${parse_total_cost(it, sr['active_fallback_ship'])[2]:.2f} — {it.get('title', '')[:75]} ({extract_legacy_ebay_id(it.get('itemId'))})": extract_legacy_ebay_id(it.get("itemId"))
                        for it in sr["bin_items"][:10]
                    }
                    chosen_listing_lbl = st.selectbox("Pick a clean Raw listing from Tab 1:", list(listing_opts.keys()), key=f"pg_pick_{sr['scan_id']}")
                    if st.button("Auto-Pull Pop & Spec ID from Listing (1 Credit)", key="btn_pg_pull"):
                        if not COMPSNIPER_API_KEY:
                            st.error("Add COMPSNIPER_API_KEY first.")
                        else:
                            try:
                                with st.spinner("Fetching /v1/items/details?priceGuide=true..."):
                                    st.session_state["price_guide_data"] = fetch_item_price_guide_cached(
                                        COMPSNIPER_API_KEY, listing_opts[chosen_listing_lbl]
                                    )
                            except Exception as e:
                                st.error(str(e))
                else:
                    st.info("No active raw Tab 1 listings available for Price Guide lookup.")

                raw_pg = st.session_state.get("price_guide_data")
                if raw_pg is not None:
                    pg_parsed = parse_price_guide_pop(raw_pg)
                    if pg_parsed:
                        if pg_parsed["description"]:
                            st.info(f"**Matched Card:** {pg_parsed['description']} *(specId: {pg_parsed['spec_id'] or 'N/A'})*")
                        pk1, pk2, pk3, pk4 = st.columns(4)
                        pk1.metric("Gem Rate", f"{pg_parsed['gem_rate']:.1f}%" if pg_parsed["gem_rate"] is not None else "N/A")
                        pk2.metric("PSA 10 Pop", f"{pg_parsed['pop_10']:,}" if pg_parsed["pop_10"] is not None else "N/A")
                        pk3.metric("PSA 9 Pop", f"{pg_parsed['pop_9']:,}" if pg_parsed["pop_9"] is not None else "N/A")
                        pk4.metric("Total Pop", f"{pg_parsed['total_pop']:,}" if pg_parsed["total_pop"] is not None else "N/A")
                    else:
                        st.warning("eBay returned `priceGuide: null` for this listing. Try another listing or use Whole-Set Filter.")
                    with st.expander("🔧 Raw priceGuide JSON (Debug)"):
                        st.json(raw_pg)

            # Method 2: Whole-set lookup + local Base-only Python filter
            with gr_tab_set:
                default_hid = parsed_psa["heading_id"] if (parsed_psa and parsed_psa["heading_id"]) else ""
                hid_input = st.text_input(
                    "PSA Set headingId (e.g., 186265 for 2020 Panini Prizm Football)",
                    value=default_hid,
                    key=f"hid_{sr['scan_id']}",
                    help="Trailing number in a psacard.com/pop/... URL. Cached 24h so every player in the set uses 0 extra credits."
                ).strip()
                if st.button("Load Whole Set & Filter to Base/Parallel (1 Credit / 24h)", key="btn_psa_set"):
                    if not COMPSNIPER_API_KEY:
                        st.error("Add COMPSNIPER_API_KEY first.")
                    elif not hid_input:
                        st.warning("Enter a PSA headingId first.")
                    else:
                        try:
                            with st.spinner("Fetching /v1/psa/set (large sets take ~10–20s)..."):
                                st.session_state["psa_set_data"] = fetch_compsniper_psa_set_cached(COMPSNIPER_API_KEY, hid_input)
                        except Exception as e:
                            st.error(str(e))

                raw_set = st.session_state.get("psa_set_data")
                if raw_set is not None:
                    set_payload = raw_set.get("data", raw_set) if isinstance(raw_set, dict) else {}
                    set_cards = set_payload.get("cards") or set_payload.get("items") or set_payload.get("results") or []
                    matched_set_cards = filter_psa_set_cards(
                        set_cards, sr["card_number"], sr["parallel_mode"], sr["specific_parallel"],
                        set_name=sr["set_name"], player_name=sr["player_name"]
                    )
                    if matched_set_cards:
                        st.success(f"Found {len(matched_set_cards)} match(es) after local Base/Parallel filtering.")
                        st.dataframe(pd.DataFrame(matched_set_cards[:15]), hide_index=True, use_container_width=True)
                    else:
                        st.warning("No exact matches after filtering—check the raw JSON keys below.")
                        with st.expander("🔧 Raw /v1/psa/set Sample JSON (Debug)"):
                            st.json(set_cards[:3] if isinstance(set_cards, list) else raw_set)

            # Method 3: Catalog search (fixed full description) -> exact /v1/psa/card
            with gr_tab_cat:
                psa_q_input = st.text_input(
                    "PSA Catalog Search Query", value=sr["default_psa_query"], key=f"psa_q_{sr['scan_id']}"
                )
                c_b1, c_b2 = st.columns(2)
                with c_b1:
                    if st.button("Step 1: Search Catalog Descriptions (1 Credit)", key="btn_psa_search"):
                        if not COMPSNIPER_API_KEY:
                            st.error("Add COMPSNIPER_API_KEY first.")
                        else:
                            try:
                                with st.spinner("Searching /v1/psa/search..."):
                                    st.session_state["psa_search_data"] = fetch_compsniper_psa_search_cached(
                                        COMPSNIPER_API_KEY, psa_q_input
                                    )
                            except Exception as e:
                                st.error(str(e))

                picked_spec = ""
                if st.session_state.get("psa_search_data") is not None:
                    search_opts = parse_psa_search_options(st.session_state["psa_search_data"])
                    if search_opts:
                        lbls = [lbl for _, lbl in search_opts]
                        chosen = st.selectbox("Select Exact PSA Spec (Full Description):", lbls, key=f"psa_pick_{sr['scan_id']}")
                        picked_spec = dict((lbl, sid) for sid, lbl in search_opts).get(chosen, "")
                    else:
                        st.warning("No catalog matches found.")

                psa_spec_input = st.text_input(
                    "Exact PSA Spec ID (auto-filled or paste manually)",
                    value=picked_spec or (parsed_pg["spec_id"] if (parsed_pg and parsed_pg["spec_id"]) else ""),
                    key=f"psa_spec_{sr['scan_id']}_{picked_spec}"
                )
                with c_b2:
                    if st.button("Step 2: Pull Gem Rate & Price-by-Grade (1 Credit)", key="btn_psa_card"):
                        if not COMPSNIPER_API_KEY:
                            st.error("Add COMPSNIPER_API_KEY first.")
                        elif not psa_q_input.strip() and not psa_spec_input.strip():
                            st.warning("Enter a search query or Spec ID.")
                        else:
                            try:
                                with st.spinner("Fetching /v1/psa/card (timeRange=0)..."):
                                    st.session_state["psa_card_data"] = fetch_compsniper_psa_card_cached(
                                        COMPSNIPER_API_KEY, psa_q_input, psa_spec_input
                                    )
                            except Exception as e:
                                st.error(str(e))

                if parsed_psa:
                    if parsed_psa["matched_title"]:
                        st.info(f"**Matched PSA Card:** {parsed_psa['matched_title']} *(specId: {parsed_psa['matched_spec_id'] or 'N/A'})*")
                    pk1, pk2, pk3, pk4 = st.columns(4)
                    pk1.metric("Gem Rate", f"{parsed_psa['gem_rate']:.1f}%" if parsed_psa["gem_rate"] is not None else "N/A")
                    pk2.metric("PSA 10 Pop", f"{parsed_psa['pop_10']:,}" if parsed_psa["pop_10"] is not None else "N/A")
                    pk3.metric("PSA 9 Pop", f"{parsed_psa['pop_9']:,}" if parsed_psa["pop_9"] is not None else "N/A")
                    pk4.metric("Total Graded", f"{parsed_psa['total_pop']:,}" if parsed_psa["total_pop"] is not None else "N/A")
                    if parsed_psa["price_rows"]:
                        st.dataframe(
                            pd.DataFrame(parsed_psa["price_rows"]),
                            column_config={
                                "Latest ($)": st.column_config.NumberColumn(format="$%.2f"),
                                "Average ($)": st.column_config.NumberColumn(format="$%.2f"),
                                "Low ($)": st.column_config.NumberColumn(format="$%.2f"),
                                "High ($)": st.column_config.NumberColumn(format="$%.2f"),
                            },
                            hide_index=True, use_container_width=True
                        )
                    if parsed_psa["sample_certs"]:
                        st.caption("Sample certs: " + ", ".join(parsed_psa["sample_certs"]))
                    with st.expander("🔧 Raw /v1/psa/card JSON (Debug)"):
                        st.json(st.session_state["psa_card_data"])

            st.divider()

        # ---- SECTION B: Multi-Year Historical Price Trends & Seasonality ----
        st.markdown("### 📈 Multi-Year Historical Trends & Monthly Seasonality")
        st.caption(
            "**Alt Sales** (`GET /v1/alt/sales`, 1 credit) returns up to **1,000 multi-year sales** across eBay, Alt, Goldin, PWCC, Heritage & Fanatics Collect "
            "(best for seasonal highs/lows). **eBay 3Y** (`GET /v1/research/sold`) returns 50 rows/page with whole-window `totals`."
        )

        hist_source = st.radio(
            "Historical Data Source",
            ["Alt Multi-Venue (up to 1,000 sales / 1 cr)", "eBay 3-Year Sold History (50/page / 1 cr)"],
            horizontal=True, key=f"hist_src_{sr['scan_id']}"
        )

        df_hist = pd.DataFrame()
        if hist_source.startswith("Alt"):
            default_alt_grade = "10" if active_mode == MODE_RAW_PSA else (sr["target_grade"].split()[-1] if sr["card_condition"] == "Graded" and sr["target_grade"] else "10")
            default_alt_grader = "PSA" if (active_mode == MODE_RAW_PSA or sr["card_condition"] == "Raw (Ungraded)") else (sr["target_grade"].split()[0].upper() if sr["target_grade"] else "PSA")
            hc1, hc2, hc3 = st.columns([3, 1, 1])
            with hc1:
                alt_kw = st.text_input("Alt Keyword", value=sr["default_alt_kw"], key=f"alt_kw_{sr['scan_id']}")
            with hc2:
                alt_grader = st.selectbox("Grader", ["PSA", "BGS", "SGC", "CGC", "raw"],
                                          index=["PSA", "BGS", "SGC", "CGC", "raw"].index(default_alt_grader) if default_alt_grader in ["PSA", "BGS", "SGC", "CGC", "raw"] else 0,
                                          key=f"alt_gr_{sr['scan_id']}")
            with hc3:
                alt_grade = st.text_input("Grade", value="" if alt_grader == "raw" else default_alt_grade, key=f"alt_gd_{sr['scan_id']}")
            if st.button("Load Alt Multi-Year Sales (1 Credit)", key="btn_alt_sales"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                else:
                    try:
                        with st.spinner("Fetching up to 1,000 sales from /v1/alt/sales (~15s on first load)..."):
                            st.session_state["alt_sales_data"] = fetch_compsniper_alt_sales_cached(
                                COMPSNIPER_API_KEY, alt_kw, grader=alt_grader, grade=alt_grade, count=1000
                            )
                    except Exception as e:
                        st.error(str(e))
            if st.session_state.get("alt_sales_data") is not None:
                df_hist, alt_val, alt_pop = parse_alt_sales(st.session_state["alt_sales_data"], include_gem_rate=allow_gem_rate)
                if alt_val is not None:
                    st.caption(f"**Alt Value Estimate:** ${alt_val:.2f}")
                with st.expander("🔧 Raw /v1/alt/sales JSON (Debug — first 2,000 chars preview)"):
                    preview_obj = st.session_state["alt_sales_data"]
                    if not allow_gem_rate:
                        preview_obj = strip_gem_rate_keys(preview_obj)
                    st.json(preview_obj)
        else:
            rc1, rc2 = st.columns([3, 1.5])
            with rc1:
                research_kw = st.text_input("Short eBay Research Keyword", value=sr["default_research_kw"], key=f"res_kw_{sr['scan_id']}")
            with rc2:
                apply_filter_3y = st.checkbox("Apply card # & parallel filter", value=True, key=f"res_filt_{sr['scan_id']}")

            rb1, rb2 = st.columns(2)
            with rb1:
                if st.button("Load eBay 3Y Page 1 (1 Credit)", key="btn_res_p1"):
                    if not COMPSNIPER_API_KEY:
                        st.error("Add COMPSNIPER_API_KEY first.")
                    else:
                        try:
                            with st.spinner("Fetching /v1/research/sold page 1..."):
                                st.session_state["research_pages"] = [fetch_compsniper_research_cached(COMPSNIPER_API_KEY, research_kw, page=1)]
                        except Exception as e:
                            st.error(str(e))
            if st.session_state.get("research_pages"):
                existing_pages = st.session_state["research_pages"]
                df_hist, totals_obj, has_next = parse_research_rows(existing_pages, apply_filter_3y, sr)
                with rb2:
                    if has_next and len(existing_pages) < 5:
                        next_pg = len(existing_pages) + 1
                        if st.button(f"Load Page {next_pg} (+50 rows, 1 Credit)", key=f"btn_res_p{next_pg}"):
                            try:
                                with st.spinner(f"Fetching page {next_pg}..."):
                                    existing_pages.append(fetch_compsniper_research_cached(COMPSNIPER_API_KEY, research_kw, page=next_pg))
                                    st.session_state["research_pages"] = existing_pages
                                    st.rerun()
                            except Exception as e:
                                st.error(str(e))
                if isinstance(totals_obj, dict):
                    st.caption(
                        f"**Whole 3Y eBay Totals (pre-filter):** {totals_obj.get('totalSold', 'N/A')} units sold | "
                        f"Avg ${clean_float(totals_obj.get('averageSoldPrice'), 0):.2f} | "
                        f"Low ${clean_float(totals_obj.get('minSoldPrice'), 0):.2f} | "
                        f"High ${clean_float(totals_obj.get('maxSoldPrice'), 0):.2f} | "
                        f"STR {totals_obj.get('sellThroughPercent', 'N/A')}%"
                    )

        # Render historical trend & monthly seasonality
        monthly_df = None
        month_idx_map = {}
        month_cnt_map = {}
        if not df_hist.empty:
            hi = float(df_hist["Price ($)"].max())
            lo = float(df_hist["Price ($)"].min())
            med = float(df_hist["Price ($)"].median())
            cur_ref = avg_item_comp if avg_item_comp > 0 else float(df_hist["Price ($)"].iloc[-1])

            h1, h2, h3, h4 = st.columns(4)
            h1.metric("Historical High", f"${hi:.2f}", f"{((cur_ref - hi)/hi*100):+.1f}% vs ref" if hi > 0 else None)
            h2.metric("Historical Low", f"${lo:.2f}", f"{((cur_ref - lo)/lo*100):+.1f}% vs ref" if lo > 0 else None)
            h3.metric("Historical Median", f"${med:.2f}")
            h4.metric("Sales Analyzed", len(df_hist))

            ch1, ch2 = st.columns(2)
            with ch1:
                st.caption("**Price Trend Over Time**")
                st.line_chart(df_hist.groupby("Date", as_index=False)["Price ($)"].mean().set_index("Date"))

            agg_choice = st.radio("Monthly Seasonality Metric", ["Median", "Mean"], horizontal=True, key=f"agg_{sr['scan_id']}")
            monthly_df, month_idx_map, month_cnt_map = compute_monthly_seasonality(df_hist, agg_method=agg_choice)

            with ch2:
                if monthly_df is not None:
                    st.caption(f"**Historical Seasonal Curve — {agg_choice} Price by Month (Jan–Dec)**")
                    chart_m = monthly_df.set_index("Month")[f"{agg_choice} ($)"].fillna(0)
                    st.bar_chart(chart_m)

            if monthly_df is not None:
                valid_m = monthly_df.dropna(subset=[f"{agg_choice} ($)"])
                if not valid_m.empty:
                    best_m = valid_m.loc[valid_m[f"{agg_choice} ($)"].idxmax()]
                    worst_m = valid_m.loc[valid_m[f"{agg_choice} ($)"].idxmin()]
                    if active_mode == MODE_PC:
                        st.info(
                            f"🏛️ **Best Month to Buy (Historically Cheapest):** **{worst_m['Month']}** (${worst_m[f'{agg_choice} ($)']:.2f}, {worst_m['Sales']} sales) "
                            f"| **Most Expensive Month:** **{best_m['Month']}** (${best_m[f'{agg_choice} ($)']:.2f}, {best_m['Sales']} sales)"
                        )
                    else:
                        st.info(
                            f"📈 **Historical Peak Month:** **{best_m['Month']}** (${best_m[f'{agg_choice} ($)']:.2f}, {best_m['Sales']} sales) "
                            f"| **Historical Low Month:** **{worst_m['Month']}** (${worst_m[f'{agg_choice} ($)']:.2f}, {worst_m['Sales']} sales)"
                        )
                with st.expander("View Monthly Seasonality Table (Jan–Dec)"):
                    st.dataframe(monthly_df, hide_index=True, use_container_width=True)

        # ---- SECTION C: PSA Service Level & Seasonal Turnaround Optimizer (ONLY in Buy Raw & Grade Mode) ----
        if active_mode == MODE_RAW_PSA and allow_gem_rate:
            st.divider()
            st.markdown("### 🧮 PSA Service Level & Seasonal Turnaround Optimizer")
            st.caption(
                "Compares active **December 2026 PSA grading tiers** (`psacard.com`) by **turnaround business days → target sell month → historical seasonal multiplier**. "
                "Turnarounds exclude weekends & U.S. federal holidays; add round-trip transit time below."
            )

            default_gem_val = min(100.0, max(0.0, float(first_not_none(
                parsed_psa["gem_rate"] if parsed_psa else None,
                parsed_pg["gem_rate"] if parsed_pg else None,
                45.0
            ))))
            default_10 = max(0.0, float(round(active_raw_psa_exit_10, 2)))
            default_9 = max(0.0, float(round(active_raw_psa_exit_9, 2)))
            default_raw = max(0.0, float(round(avg_total_comp if avg_total_comp > 0 else (parsed_psa["raw_est"] if (parsed_psa and parsed_psa["raw_est"]) else 0.0), 2)))

            ic1, ic2, ic3, ic4 = st.columns(4)
            with ic1:
                opt_gem = st.number_input("Gem Rate (%)", value=default_gem_val, min_value=0.0, max_value=100.0, step=1.0, key=f"ogem_{sr['scan_id']}_{default_gem_val}")
            with ic2:
                opt_psa10 = st.number_input("Baseline PSA 10 Value ($)", value=default_10, min_value=0.0, step=5.0, key=f"o10_{sr['scan_id']}_{default_10}")
            with ic3:
                opt_psa9 = st.number_input("Baseline PSA 9 Value ($)", value=default_9, min_value=0.0, step=5.0, key=f"o9_{sr['scan_id']}_{default_9}")
            with ic4:
                opt_raw = st.number_input("Raw Buy Cost ($)", value=default_raw, min_value=0.0, step=1.0, key=f"oraw_{sr['scan_id']}_{default_raw}")

            tc1, tc2, tc3, tc4 = st.columns([2.2, 1, 1, 1.2])
            with tc1:
                selected_tier_names = st.multiselect(
                    "Select PSA Service Levels to Compare",
                    [t["name"] for t in PSA_SERVICE_LEVELS],
                    default=DEFAULT_PSA_TIERS,
                    key=f"tiers_{sr['scan_id']}"
                )
            with tc2:
                sub_cards = st.number_input("Cards in Order", min_value=1, max_value=100, value=int(sr["psa_sub_size"]), step=1, key=f"scards_{sr['scan_id']}")
            with tc3:
                inbound_per_card = st.number_input("Inbound Ship / Card ($)", min_value=0.0, value=1.50, step=0.50, key=f"inb_{sr['scan_id']}")
            with tc4:
                transit_biz_days = st.number_input("Transit Buffer (Biz Days)", min_value=0, max_value=30, value=8, step=1, key=f"trns_{sr['scan_id']}")

            use_seasonality = st.checkbox(
                "Apply Historical Monthly Seasonal Multiplier (requires loaded Alt Sales or eBay 3Y above; falls back to 1.0x when empty)",
                value=True, key=f"useseas_{sr['scan_id']}"
            )

            if opt_psa10 > 0 and selected_tier_names:
                today_dt = date.today()
                ret_ship_per_card, ret_ship_total, _ = calc_psa_return_ship_per_card(sub_cards, opt_psa10)
                st.caption(
                    f"Estimated PSA domestic return postage: **${ret_ship_total:.2f}** total (**${ret_ship_per_card:.2f}/card** across {sub_cards} card(s)); "
                    f"inbound allowance: **${inbound_per_card:.2f}/card**."
                )

                tier_rows = []
                for t_name in selected_tier_names:
                    t = PSA_TIER_MAP[t_name]
                    min_ready = add_business_days(today_dt, t["min_days"] + transit_biz_days)
                    max_ready = add_business_days(today_dt, t["max_days"] + transit_biz_days)
                    mid_ready = add_business_days(today_dt, ((t["min_days"] + t["max_days"]) / 2.0) + transit_biz_days)
                    cal_days_tied = max(7, (mid_ready - today_dt).days)
                    months_tied = cal_days_tied / 30.44

                    m_num = mid_ready.month
                    m_lbl = mid_ready.strftime("%b %Y")
                    s_mult = month_idx_map.get(m_num, 1.0) if (use_seasonality and month_idx_map) else 1.0
                    s_cnt = month_cnt_map.get(m_num, 0) if month_cnt_map else 0

                    adj_10 = round(opt_psa10 * s_mult, 2)
                    adj_9 = round(opt_psa9 * s_mult, 2)
                    tier_total_cost = round(t["price"] + ret_ship_per_card + inbound_per_card, 2)

                    ev_net, ev_profit, ev_margin, best10_profit = calc_psa_ev_for_exit(
                        opt_raw, tier_total_cost, opt_gem, adj_10, adj_9, is_ebay_store, promoted_pct
                    )
                    profit_per_mo = round(ev_profit / max(0.25, months_tied), 2)

                    flags = []
                    if adj_10 > t["max_insured"]:
                        flags.append("⚠️ Upcharge Risk (Over Max Value)")
                    if t["name"] == "Bulk" and sub_cards < 15:
                        flags.append("⚠️ Needs 15+ Cards")
                    if use_seasonality and month_idx_map and s_cnt < 3:
                        flags.append(f"⚠️ Low Sample (n={s_cnt})")

                    tier_rows.append({
                        "PSA Tier": t["name"],
                        "Tier Fee ($)": t["price"],
                        "All-In Grade ($)": tier_total_cost,
                        "Max Insured ($)": t["max_insured"],
                        "Est. Back Window": f"{min_ready.strftime('%b %d')}–{max_ready.strftime('%b %d, %Y')}",
                        "Target Month": m_lbl,
                        "Seasonal Mult": f"{s_mult:.2f}x" + (f" (n={s_cnt})" if month_idx_map else " (flat)"),
                        "Adj. PSA 10 ($)": adj_10,
                        "EV Profit ($)": ev_profit,
                        "EV Margin (%)": ev_margin,
                        "EV Profit / Mo ($)": profit_per_mo,
                        "If PSA 10 Profit ($)": best10_profit,
                        "Flags / Notes": " | ".join(flags) if flags else t["note"],
                    })

                df_tiers = pd.DataFrame(tier_rows)
                st.dataframe(
                    df_tiers.sort_values(by="EV Profit ($)", ascending=False),
                    column_config={
                        "Tier Fee ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "All-In Grade ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Max Insured ($)": st.column_config.NumberColumn(format="$%,d"),
                        "Adj. PSA 10 ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "EV Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "EV Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                        "EV Profit / Mo ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "If PSA 10 Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    },
                    hide_index=True,
                    use_container_width=True
                )

                eligible = df_tiers[~df_tiers["Flags / Notes"].str.contains("Upcharge Risk|Needs 15\\+", na=False)]
                pool = eligible if not eligible.empty else df_tiers
                best_ev_row = pool.loc[pool["EV Profit ($)"].idxmax()]
                best_vel_row = pool.loc[pool["EV Profit / Mo ($)"].idxmax()]
                st.success(
                    f"**Best Total EV Profit:** **{best_ev_row['PSA Tier']}** (${best_ev_row['EV Profit ($)']:.2f} profit, "
                    f"{best_ev_row['EV Margin (%)']:.1f}% margin, lands **{best_ev_row['Target Month']}** at {best_ev_row['Seasonal Mult']})  \n"
                    f"**Best Capital Velocity ($/Month Tied Up):** **{best_vel_row['PSA Tier']}** "
                    f"(${best_vel_row['EV Profit / Mo ($)']:.2f}/mo, lands **{best_vel_row['Target Month']}**)"
                )
            elif opt_psa10 == 0:
                st.info("Enter a **Baseline PSA 10 Value ($)** above (or pull `/v1/psa/card` / graded benchmarks) to compare all PSA grading tiers.")

# =====================================================================
# --- 3. Standalone Card Ladder & Slab Cert Lookup (Gem Rate Gated) ---
# =====================================================================
st.divider()
st.subheader("🪪 Card Ladder CL Value & Slab Cert Lookup (On-Demand)")

# Check whether the active search allows gem rate (strictly Raw only)
cert_show_gem_rate = (card_condition == "Raw (Ungraded)") and (search_mode in (MODE_RAW_PSA, MODE_PC))
if not cert_show_gem_rate:
    st.caption("Each selected endpoint costs **1 CompSniper credit**. *(Gem Rate is hidden during Graded searches.)*")
else:
    st.caption("Each selected endpoint costs **1 CompSniper credit**. *(Raw search active: Gem Rate enabled.)*")

cl_c1, cl_c2, cl_c3, cl_c4 = st.columns([2, 1.2, 1.6, 1.6])
with cl_c1:
    cert_input = st.text_input("Certification Number", placeholder="e.g., 85123456").strip()
with cl_c2:
    cert_grader = st.selectbox("Grader", ["PSA", "BGS", "CGC", "SGC"], index=0)
with cl_c3:
    do_cardladder = st.checkbox("Card Ladder CL Value (1 cr)", value=True)
with cl_c4:
    do_psa_cert = st.checkbox(
        "PSA Cert & Pop (1 cr)", value=(cert_grader == "PSA"), disabled=(cert_grader != "PSA")
    )

if st.button("Run Cert Lookup", key="btn_cert_lookup"):
    if not COMPSNIPER_API_KEY:
        st.error("Add your COMPSNIPER_API_KEY first.")
    elif not cert_input:
        st.warning("Enter a Certification Number first.")
    else:
        results = {}
        if do_cardladder:
            try:
                with st.spinner("Fetching /v1/cardladder/cert..."):
                    results["cardladder"] = fetch_compsniper_cardladder_cert_cached(COMPSNIPER_API_KEY, cert_input, cert_grader)
            except Exception as e:
                results["cardladder_error"] = str(e)
        if do_psa_cert and cert_grader == "PSA":
            try:
                with st.spinner("Fetching /v1/psa/cert..."):
                    results["psa_cert"] = fetch_compsniper_psa_cert_cached(COMPSNIPER_API_KEY, cert_input)
            except Exception as e:
                results["psa_cert_error"] = str(e)
        st.session_state["cert_lookup_data"] = results

cert_data = st.session_state.get("cert_lookup_data")
if cert_data:
    res_l, res_r = st.columns(2)
    with res_l:
        if "cardladder_error" in cert_data:
            st.error(cert_data["cardladder_error"])
        elif "cardladder" in cert_data:
            cl_raw = cert_data["cardladder"]
            cl_payload = cl_raw.get("data", cl_raw) if isinstance(cl_raw, dict) else {}
            if not isinstance(cl_payload, dict):
                cl_payload = {}
            cl_val = clean_float(first_not_none(cl_payload.get("value"), cl_payload.get("clValue"), cl_payload.get("estimatedValue")))
            st.markdown("#### Card Ladder Result")
            if cl_val is not None:
                st.metric("Card Ladder CL Value", f"${cl_val:.2f}")
            with st.expander("View Full Card Ladder JSON", expanded=(cl_val is None)):
                st.json(cl_raw)

    with res_r:
        if "psa_cert_error" in cert_data:
            st.error(cert_data["psa_cert_error"])
        elif "psa_cert" in cert_data:
            pc_raw = cert_data["psa_cert"]
            pc = pc_raw.get("data", pc_raw) if isinstance(pc_raw, dict) else {}
            if not isinstance(pc, dict):
                pc = {}
            pop_dict = pc.get("population") if isinstance(pc.get("population"), dict) else {}
            st.markdown("#### PSA Cert Verification")
            if cert_show_gem_rate:
                pc1, pc2, pc3, pc4 = st.columns(4)
                gr_val = clean_float(first_not_none(pop_dict.get("gemRate"), pc.get("gemRate")))
                if gr_val is not None and 0 < gr_val <= 1.0:
                    gr_val *= 100.0
                pc1.metric("Grade", str(first_not_none(pc.get("grade"), pc.get("cardGrade"), "See JSON")))
                pc2.metric("Pop", str(first_not_none(pop_dict.get("atGrade"), pc.get("totalPopulation"), pc.get("population"), "See JSON")))
                pc3.metric("Pop Higher", str(first_not_none(pop_dict.get("higher"), pc.get("populationHigher"), pc.get("popHigher"), "See JSON")))
                pc4.metric("Gem Rate", f"{gr_val:.1f}%" if gr_val is not None else "N/A")
                with st.expander("View Full PSA Cert JSON"):
                    st.json(pc_raw)
            else:
                pc1, pc2, pc3 = st.columns(3)
                pc1.metric("Grade", str(first_not_none(pc.get("grade"), pc.get("cardGrade"), "See JSON")))
                pc2.metric("Pop", str(first_not_none(pop_dict.get("atGrade"), pc.get("totalPopulation"), pc.get("population"), "See JSON")))
                pc3.metric("Pop Higher", str(first_not_none(pop_dict.get("higher"), pc.get("populationHigher"), pc.get("popHigher"), "See JSON")))
                with st.expander("View PSA Cert JSON (Gem Rate Stripped)"):
                    st.json(strip_gem_rate_keys(pc_raw))
