import streamlit as st
import pandas as pd
import requests
import base64
import re
import uuid
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

# --- Page Config ---
st.set_page_config(page_title="Grassi Cards: Pro Arbitrage Scanner", layout="wide")
st.title("📈 Grassi Cards: Pro Arbitrage Scanner")

COMPSNIPER_BASE = "https://api.compsniper.com"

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

PANINI_BRAND_KEYWORDS = {
    "prizm", "mosaic", "optic", "select", "donruss", "contenders",
    "national treasures", "immaculate", "spectra", "chronicles",
    "flux", "obsidian", "certified", "absolute", "phoenix", "illusions"
}

TOPPS_BRAND_KEYWORDS = {
    "heritage", "stadium club", "finest", "allen & ginter",
    "inception", "tribute", "pristine", "cosmic chrome"
}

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
for state_key in ("scan_results", "psa_search_data", "psa_card_data", "research_data", "cert_lookup_data"):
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

def extract_comp_price(item):
    """Prefers acceptedOfferPrice when acceptedOfferPriceStatus == 'found', else falls back to soldPrice/price."""
    status = str(item.get("acceptedOfferPriceStatus", "")).strip().lower()
    accepted = clean_float(item.get("acceptedOfferPrice"))
    sold = clean_float(item.get("soldPrice"))
    fallback = clean_float(item.get("price"))

    if status == "found" and accepted is not None and accepted > 0:
        return accepted, "Accepted BO"
    if accepted is not None and accepted > 0 and sold is None:
        return accepted, "Accepted BO"
    if sold is not None and sold > 0:
        return sold, "Sold Price"
    if fallback is not None and fallback > 0:
        return fallback, "Sold Price"
    return 0.0, "N/A"

# --- Fee, Net Profit & Grading EV Helpers ---
def calc_ebay_fees(sale_price, is_store=False, promoted_pct=3.5):
    """
    Calculates eBay Trading Card Final Value Fee, per-order fee, and Promoted Listings fee.
    - Standard: 13.25% up to $7,500 per item (2.35% above)
    - Eligible eBay Store: 12.35% up to $2,500 per item (2.35% above)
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
    """Returns (net_profit, net_margin_pct, net_proceeds) for flipping a card at est_exit_price."""
    if est_exit_price is None or est_exit_price <= 0:
        return None, None, 0.0
    fvf, per_order, promoted = calc_ebay_fees(est_exit_price, is_store=is_store, promoted_pct=promoted_pct)
    net_proceeds = est_exit_price - fvf - per_order - promoted
    net_profit = net_proceeds - buy_total_cost
    net_margin_pct = (net_profit / est_exit_price) * 100.0
    return round(net_profit, 2), round(net_margin_pct, 1), round(net_proceeds, 2)

def calc_max_buy_for_margin(est_exit_price, target_margin_pct, is_store=False, promoted_pct=3.5):
    """Returns maximum all-in buy cost to achieve target_margin_pct on est_exit_price."""
    if est_exit_price is None or est_exit_price <= 0:
        return 0.0
    _, _, net_proceeds = calc_flip_metrics(0.0, est_exit_price, is_store=is_store, promoted_pct=promoted_pct)
    return max(0.0, round(net_proceeds - (est_exit_price * (target_margin_pct / 100.0)), 2))

# --- Sidebar: API Credentials & Strategy Settings ---
with st.sidebar:
    st.header("🔑 eBay Browse API Credentials")
    EBAY_APP_ID = st.text_input(
        "App ID (Client ID)",
        value=load_secret("EBAY_APP_ID"),
        type="password"
    ).strip()
    EBAY_CERT_ID = st.text_input(
        "Cert ID (Client Secret)",
        value=load_secret("EBAY_CERT_ID"),
        type="password"
    ).strip()

    st.divider()
    st.header("🎯 CompSniper API")
    COMPSNIPER_API_KEY = st.text_input(
        "CompSniper API Key",
        value=load_secret("COMPSNIPER_API_KEY"),
        type="password",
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
        help="Typical default range is 3%–4%. Buyer-paid shipping is assumed to cover postage."
    )
    target_margin_pct = st.slider(
        "Target Net Margin Flag (%)",
        min_value=5, max_value=40, value=15, step=1,
        help="15% minimum (15%–20% typical flip target). Profit ÷ Resale Item Price."
    )
    psa_grading_fee = st.number_input(
        "PSA Grading Fee for Raw EV ($)",
        min_value=0.0, value=31.99, step=1.00,
        help="Defaults to PSA Value Bulk ($31.99). Adjust for higher tiers or prep/shipping costs."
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

# --- Parallel, Card Number, Grade & Query Filtering Helpers ---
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

# --- eBay Browse API Helpers ---
@st.cache_data(ttl=6000)
def get_ebay_oauth_token(app_id, cert_id):
    """Generates an OAuth Application Access Token for the eBay Browse API."""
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
    """Queries eBay Browse API item_summary/search endpoint."""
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
    """Fetches individual item details to retrieve watchCount if available."""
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

# --- CompSniper Cached API Helpers (1 credit per unique query, cached 1 hour) ---
@st.cache_data(ttl=3600)
def fetch_compsniper_scrape_cached(api_key, search_query):
    """
    Main Scan: GET /v1/scrape (1 credit) with bestOfferPrice=true and relevance=true.
    """
    params = {
        "keyword": search_query,
        "ebaySite": "ebay.com",
        "bestOfferPrice": "true",
        "relevance": "true",
    }
    return compsniper_get(api_key, "/v1/scrape", params, timeout=25)

@st.cache_data(ttl=3600)
def fetch_compsniper_psa_search_cached(api_key, keyword):
    """
    On-demand PSA Catalog Search: GET /v1/psa/search (1 credit) to find exact specId and variety.
    """
    params = {"keyword": keyword.strip(), "count": "20"}
    return compsniper_get(api_key, "/v1/psa/search", params, timeout=25)

@st.cache_data(ttl=3600)
def fetch_compsniper_psa_card_cached(api_key, query_text="", spec_id=""):
    """
    On-demand PSA Gem Rate & Pop Report: GET /v1/psa/card (1 credit, timeRange=0).
    Uses specId when provided; otherwise sends required 'keyword' parameter.
    """
    if spec_id and spec_id.strip():
        params = {"specId": spec_id.strip(), "timeRange": "0", "count": "20"}
    else:
        params = {"keyword": query_text.strip(), "timeRange": "0", "count": "20"}
    return compsniper_get(api_key, "/v1/psa/card", params, timeout=25)

@st.cache_data(ttl=3600)
def fetch_compsniper_research_cached(api_key, keyword):
    """
    On-demand 3-Year Sold History: GET /v1/research/sold (1 credit, singleUnitOnly=true).
    """
    today_utc = datetime.now(timezone.utc).date()
    start_date = (today_utc - timedelta(days=1094)).strftime("%Y-%m-%d")
    end_date = today_utc.strftime("%Y-%m-%d")
    params = {
        "keyword": keyword.strip(),
        "startDate": start_date,
        "endDate": end_date,
        "sort": "lastSoldDescending",
        "limit": "50",
        "singleUnitOnly": "true",
        "relevance": "true",
    }
    return compsniper_get(api_key, "/v1/research/sold", params, timeout=60)

@st.cache_data(ttl=3600)
def fetch_compsniper_cardladder_cert_cached(api_key, cert_num, grader):
    """On-demand Card Ladder CL Value lookup: GET /v1/cardladder/cert (1 credit)."""
    params = {"cert": cert_num.strip(), "grader": grader.lower()}
    return compsniper_get(api_key, "/v1/cardladder/cert", params, timeout=25)

@st.cache_data(ttl=3600)
def fetch_compsniper_psa_cert_cached(api_key, cert_num):
    """On-demand PSA Cert verification & population-higher lookup: GET /v1/psa/cert (1 credit)."""
    params = {"cert": cert_num.strip()}
    return compsniper_get(api_key, "/v1/psa/cert", params, timeout=25)

def parse_compsniper_scrape(
    data, fallback_ship, condition_type, grade, mode, specific_parallel,
    exclude_csv, exclude_numbered, player="", card_set="", card_num="", max_comps=MAX_COMPS
):
    """Filters /v1/scrape results into comp records, 30-day volume, and p25/p75 volatility stats."""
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
    """Parses /v1/psa/search response into selectable (spec_id, display_label) tuples."""
    payload = raw_search.get("data", raw_search) if isinstance(raw_search, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("cards") or []
    options = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            spec_id = str(first_not_none(it.get("specId"), it.get("id"), "")).strip()
            if not spec_id:
                continue
            year = str(it.get("year") or "").strip()
            set_nm = str(it.get("setName") or it.get("set") or "").strip()
            c_num = str(it.get("cardNumber") or it.get("number") or "").strip()
            subj = str(it.get("subject") or it.get("player") or it.get("name") or "").strip()
            var = str(it.get("variety") or it.get("parallel") or "Base").strip() or "Base"
            desc = str(it.get("description") or "").strip()
            summary = " ".join(p for p in [year, set_nm, c_num, subj] if p) or desc
            label = f"{summary} — [{var}] (specId: {spec_id})"
            options.append((spec_id, label))
    return options

def parse_psa_card_summary(raw_data):
    """Extracts matched card info, gem rate, pop counts, priceByGrade stats, and sample certs from /v1/psa/card."""
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}

    card_obj = payload.get("card") if isinstance(payload.get("card"), dict) else {}
    matched_spec_id = str(first_not_none(card_obj.get("specId"), payload.get("specId"), "")).strip()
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
                        entry.get("count"),
                        entry.get("pop"),
                        entry.get("population"),
                        entry.get("total"),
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
            pop_obj.get("total"),
            pop_obj.get("totalGraded"),
            payload.get("totalPop"),
            payload.get("totalGraded"),
        )
    )
    gem_rate = clean_float(
        first_not_none(
            pop_obj.get("gemRate"),
            payload.get("gemRate"),
            payload.get("psa10GemRate"),
        )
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
        payload.get("priceByGrade")
        or payload.get("prices")
        or payload.get("gradeStats")
        or payload.get("stats")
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
    """Returns (hours_left, formatted_time_left, formatted_eastern_end, is_off_peak_et)."""
    dt_utc = parse_iso_date(end_date_str)
    if not dt_utc:
        return None, "N/A", "N/A", False
    now_utc = datetime.now(timezone.utc)
    delta_secs = (dt_utc - now_utc).total_seconds()
    hours_left = delta_secs / 3600.0

    if delta_secs <= 0:
        time_left_str = "Ended"
    else:
        total_mins = int(delta_secs // 60)
        hrs, mins = divmod(total_mins, 60)
        time_left_str = f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m"

    dt_et = dt_utc.astimezone(EASTERN_TZ)
    et_str = dt_et.strftime("%b %d, %I:%M %p ET")
    off_peak = 2 <= dt_et.hour < 7
    return hours_left, time_left_str, et_str, off_peak

# --- Main Input Section ---
cond_col1, cond_col2 = st.columns([1.5, 2.5])
with cond_col1:
    card_condition = st.radio(
        "Card Condition",
        ["Graded", "Raw (Ungraded)"],
        horizontal=True
    )

target_grade = ""
if card_condition == "Graded":
    with cond_col2:
        g_col1, g_col2 = st.columns([1.5, 1.5])
        with g_col1:
            grade_choice = st.selectbox(
                "Target Grade",
                ["PSA 10", "PSA 9", "PSA 8", "BGS 9.5", "BGS 9", "SGC 10", "SGC 9.5", "CGC 10", "Custom..."],
                index=0
            )
        if grade_choice == "Custom...":
            with g_col2:
                target_grade = st.text_input("Custom Grade", placeholder="e.g., PSA 7, BGS 10, TAG 10").strip()
        else:
            target_grade = grade_choice

active_fallback_ship = default_slab_shipping if card_condition == "Graded" else default_raw_shipping

col1, col2, col3, col4 = st.columns([2, 2, 1.3, 1.7])
with col1:
    player_name = st.text_input("Player Name", placeholder="e.g., Joe Burrow")
with col2:
    set_name = st.text_input("Set Name", placeholder="e.g., 2020 Prizm")
with col3:
    card_number = st.text_input("Card # (Optional)", placeholder="e.g., 307 or BCP-50")
with col4:
    parallel_mode = st.selectbox(
        "Parallel / Variation Filter",
        ["Base Only", "Specific Parallel", "All Parallels"],
        index=0
    )

specific_parallel = ""
if parallel_mode == "Specific Parallel":
    specific_parallel = st.text_input(
        "Target Parallel Keyword",
        placeholder="e.g., Silver, Mojo, Blue Refractor, Lazer"
    )

if parallel_mode in ("Base Only", "Specific Parallel"):
    with st.expander("🛠️ Parallel Exclusion Keywords (Customize)", expanded=(parallel_mode == "Specific Parallel")):
        default_excl = DEFAULT_BASE_EXCLUDES if parallel_mode == "Base Only" else "auto, autograph, printing plate"
        exclude_keywords = st.text_area(
            "Exclude listings containing any of these words (comma-separated):",
            value=default_excl,
            height=70
        )
        exclude_numbered = st.checkbox("Exclude serial-numbered cards (e.g., /499, /99, /25)", value=True)
else:
    exclude_keywords = ""
    exclude_numbered = False

c_comp1, c_comp2 = st.columns([3, 2])
with c_comp1:
    comps_input = st.text_input(
        f"Manual Sold Comps Override (Optional, up to last {MAX_COMPS} sales, comma-separated $)",
        placeholder="Auto-filled via CompSniper when key is set",
        help="Leave blank to pull accepted Best Offer + sold comps from CompSniper automatically."
    )
with c_comp2:
    manual_sold_30d = st.number_input(
        "Manual 30-Day Sold Volume (Auto-updated w/ CompSniper)",
        min_value=0, value=10, step=1
    )

fetch_watchers = st.checkbox(
    "Fetch Watcher Counts for Flagged Deals (uses 1 extra eBay API call per deal)",
    value=True
)

# --- Main Scan Button (1 CompSniper Credit, stored in session_state) ---
if st.button("Scan eBay Market (1 CompSniper Credit)", type="primary"):
    if not EBAY_APP_ID or not EBAY_CERT_ID:
        st.error("Please enter your eBay App ID and Cert ID in the sidebar.")
    elif not player_name or not set_name:
        st.warning("Please enter both a Player Name and Set Name.")
    elif card_condition == "Graded" and not target_grade:
        st.warning("Please enter a Custom Grade (or pick one from the Target Grade dropdown).")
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
                        player=player_name, card_set=set_name, card_num=card_number,
                        max_comps=MAX_COMPS
                    )
                    if auto_sold_30d > 0:
                        sold_30d_count = auto_sold_30d
            except Exception as e:
                scrape_warning = f"CompSniper lookup failed ({e}). Falling back to manual comps if entered."
        elif comps_input.strip():
            try:
                manual_vals = [
                    float(x.strip().replace("$", ""))
                    for x in comps_input.split(",") if x.strip()
                ][:MAX_COMPS]
                for idx, val in enumerate(manual_vals, start=1):
                    comp_records.append({
                        "Date": "Manual",
                        "Title": f"Manual Comp #{idx}",
                        "Price Source": "Manual",
                        "Sold Price ($)": round(val, 2),
                        "Shipping ($)": 0.00,
                        "Total ($)": round(val, 2),
                        "URL": None,
                    })
            except ValueError:
                st.error("Invalid format in Manual Sold Comps. Use numbers separated by commas.")
                st.stop()

        # Pre-tag lowest and highest as unchecked initially (user can toggle freely afterwards)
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

        # Fetch live eBay Browse API data
        try:
            with st.spinner("Scanning live eBay listings, 24h auctions, cross-grades & broad titles..."):
                token = get_ebay_oauth_token(EBAY_APP_ID, EBAY_CERT_ID)

                # Active BIN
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

                # Watcher counts for stale Best Offer or casual seller listings
                watch_map = {}
                if fetch_watchers:
                    for it in bin_items:
                        buying_opts = it.get("buyingOptions", [])
                        age_days = days_since_listed(it.get("itemCreationDate"))
                        is_stale_bo = ("BEST_OFFER" in buying_opts) and (age_days is not None and age_days >= stale_days_threshold)
                        fb_score = it.get("seller", {}).get("feedbackScore", 9999)
                        if is_stale_bo or fb_score <= casual_seller_max_fb:
                            watch_map[it["itemId"]] = get_item_watch_count(token, it["itemId"])

                # Single Auction API call covering 24h + Off-Peak/Low-Bid tabs
                now_utc = datetime.now(timezone.utc)
                max_auc_hours = max(24, int(auction_hours_left))
                end_window = (now_utc + timedelta(hours=max_auc_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
                auc_filter = f"buyingOptions:{{AUCTION}},itemEndDate:[..{end_window}]"
                auc_data = search_browse_api(
                    token, base_query, filter_str=auc_filter, sort="endingSoonest", limit=100
                )
                all_auc_items = [
                    it for it in auc_data.get("itemSummaries", [])
                    if matches_card_filter(
                        it.get("title", ""), card_condition, target_grade, parallel_mode, specific_parallel,
                        exclude_keywords, exclude_numbered,
                        player=player_name, card_set=set_name, card_num=card_number
                    )
                ]

                # Cross-Grade & Raw Benchmarks
                benchmark_targets = [
                    ("Graded", "PSA 10"),
                    ("Graded", "PSA 9"),
                    ("Graded", "BGS 9.5"),
                    ("Graded", "SGC 10"),
                    ("Raw (Ungraded)", "")
                ]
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
                            "cond": b_cond,
                            "grade": b_grade,
                            "label": b_grade if b_cond == "Graded" else "Raw (Ungraded)",
                            "ship": default_slab_shipping if b_cond == "Graded" else default_raw_shipping,
                            "item": b_items[0],
                        })

                # Broad Search / Missing Item Specifics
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

                # Reset card-specific deep-dive data on new scan
                st.session_state["psa_search_data"] = None
                st.session_state["psa_card_data"] = None
                st.session_state["research_data"] = None
                st.session_state["scan_results"] = {
                    "scan_id": uuid.uuid4().hex[:8],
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
                    "p25": p25,
                    "p75": p75,
                    "comp_rows": initial_df_rows,
                    "raw_scrape_json": raw_scrape_json,
                    "scrape_warning": scrape_warning,
                    "bin_items": bin_items,
                    "watch_map": watch_map,
                    "all_auc_items": all_auc_items,
                    "cross_grade_items": cross_grade_items,
                    "broad_items": broad_items,
                    "default_psa_query": build_default_psa_query(
                        set_name, player_name, card_number, specific_parallel
                    ),
                    "default_research_kw": build_research_keyword(
                        player_name, set_name, card_number, card_condition, target_grade, parallel_mode, specific_parallel
                    ),
                }
        except Exception as e:
            st.error(f"Scan Error: {e}")

# --- Render Persistent Scan Dashboard ---
sr = st.session_state.get("scan_results")
if sr:
    st.divider()
    st.caption(f"Showing **{sr['condition_label']}** | Query: `{sr['base_query']}`")
    if sr["scrape_warning"]:
        st.warning(sr["scrape_warning"])

    # --- Interactive Comp Review Table (st.data_editor) ---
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
                "Include": st.column_config.CheckboxColumn("Include?", default=True, help="Uncheck to exclude from comp average"),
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

    # Fee & Target Calculations (resale exit uses avg_item_comp since buyer-paid shipping offsets postage)
    target_buy_discount = avg_total_comp * (1 - discount_pct / 100.0) if avg_total_comp > 0 else 0.0
    max_buy_margin = calc_max_buy_for_margin(
        avg_item_comp, target_margin_pct, is_store=is_ebay_store, promoted_pct=promoted_pct
    )
    str_pct = (sr["sold_30d_count"] / sr["total_active"] * 100) if sr["total_active"] > 0 else 0.0

    # Volatility read from p25/p75 if returned by CompSniper
    volatility_text = "N/A"
    if sr["p25"] is not None and sr["p75"] is not None and avg_total_comp > 0:
        spread_pct = ((sr["p75"] - sr["p25"]) / (2 * avg_total_comp)) * 100
        volatility_text = f"±{spread_pct:.1f}% (p25 ${sr['p25']:.0f} – p75 ${sr['p75']:.0f})"

    # KPI Row
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric(
        "Avg Comp (All-In)",
        f"${avg_total_comp:.2f}" if avg_total_comp else "Not Set",
        f"{included_count} of {len(comp_rows)} checked | Item ${avg_item_comp:.2f}" if comp_rows else None
    )
    m2.metric("Median Comp", f"${median_total_comp:.2f}" if median_total_comp else "Not Set")
    m3.metric(
        f"Max Buy ({target_margin_pct}% Net Margin)",
        f"${max_buy_margin:.2f}" if avg_item_comp else "Not Set",
        f"Discount target: ${target_buy_discount:.2f}" if target_buy_discount else None
    )
    m4.metric("Sell-Through Rate", f"{str_pct:.1f}%", f"{sr['sold_30d_count']} sold / {sr['total_active']} active")
    m5.metric("Market Spread", volatility_text)

    if avg_item_comp > 0:
        fvf_ex, ord_ex, promo_ex = calc_ebay_fees(avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct)
        st.caption(
            f"Est. selling fees at ${avg_item_comp:.2f} item resale: "
            f"FVF **${fvf_ex:.2f}** + Order Fee **${ord_ex:.2f}** + Promoted ({promoted_pct:.1f}%) **${promo_ex:.2f}** "
            f"= **${fvf_ex + ord_ex + promo_ex:.2f}** total *(buyer-paid shipping assumed to cover postage; fees on buyer shipping/sales tax may add slightly)*"
        )

    # --- Dashboard Tabs ---
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "🎯 Buy It Now & Stale Best Offers",
        "⏳ Auctions Ending in 24h",
        "⏰ Off-Peak / Low-Bid Auctions",
        "⚖️ Cross-Grade & Raw Spreads",
        "🔍 Broad / Missing Specifics",
        "📊 Gem Rate, Pop & 3Y History"
    ])

    # TAB 1: BIN Deals + Net Profit & Margin
    with tab1:
        rows = []
        for item in sr["bin_items"]:
            price, ship, total = parse_total_cost(item, sr["active_fallback_ship"])
            buying_opts = item.get("buyingOptions", [])
            has_bo = "BEST_OFFER" in buying_opts
            age_days = days_since_listed(item.get("itemCreationDate"))
            is_stale_bo = has_bo and (age_days is not None and age_days >= stale_days_threshold)

            fb_score = item.get("seller", {}).get("feedbackScore", 9999)
            is_casual = fb_score <= casual_seller_max_fb
            is_price_deal = (target_buy_discount > 0 and total <= target_buy_discount)

            net_profit, net_margin, _ = calc_flip_metrics(
                total, avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct
            )
            meets_margin = (net_margin is not None and net_margin >= target_margin_pct)

            flags = []
            if meets_margin:
                flags.append(f"💎 {target_margin_pct}%+ Margin")
            elif is_price_deal:
                flags.append("🔥 Under Target")
            if is_stale_bo:
                flags.append("📉 Stale Best Offer")
            if is_casual:
                flags.append("👤 Casual Seller")

            watchers = sr["watch_map"].get(item["itemId"], "—")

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
            df_bin = pd.DataFrame(rows).sort_values(by="Buy + Ship ($)")
            st.dataframe(
                df_bin,
                column_config={
                    "Buy + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Listing"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No active {sr['condition_label']} Buy It Now listings found matching this card and parallel.")

    # TAB 2: Auctions Ending in Next 24h + Net Profit & Margin
    with tab2:
        auc_24h_rows = []
        for item in sr["all_auc_items"]:
            hrs_left, time_left_str, et_str, off_peak = parse_auction_timing(item.get("itemEndDate", ""))
            if hrs_left is not None and 0 <= hrs_left <= 24:
                _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
                bids = item.get("bidCount", 0)
                pct_of_comp = round((total / avg_total_comp) * 100, 1) if avg_total_comp > 0 else None
                net_profit, net_margin, _ = calc_flip_metrics(
                    total, avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct
                )

                auc_flags = []
                if net_margin is not None and net_margin >= target_margin_pct:
                    auc_flags.append(f"💎 {target_margin_pct}%+ Margin")
                elif target_buy_discount > 0 and total <= target_buy_discount:
                    auc_flags.append("🔥 Under Target")
                if off_peak:
                    auc_flags.append("🌙 Off-Peak")
                if bids <= max_auction_bids:
                    auc_flags.append("👀 Low Bids")

                auc_24h_rows.append({
                    "Signals": " | ".join(auc_flags) if auc_flags else "Standard",
                    "Time Left": time_left_str,
                    "Title": item.get("title", ""),
                    "Bid + Ship ($)": round(total, 2),
                    "Est. Profit ($)": net_profit,
                    "Net Margin (%)": net_margin,
                    "% of Comp": pct_of_comp,
                    "Bids": bids,
                    "Ends (ET)": et_str,
                    "URL": item.get("itemWebUrl", "")
                })

        if auc_24h_rows:
            st.dataframe(
                pd.DataFrame(auc_24h_rows),
                column_config={
                    "Bid + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "% of Comp": st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Auction"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No {sr['condition_label']} auctions ending within the next 24 hours.")

    # TAB 3: Off-Peak / Low-Bid Auctions
    with tab3:
        auc_rows = []
        for item in sr["all_auc_items"]:
            bids = item.get("bidCount", 0)
            hrs_left, time_left_str, et_str, off_peak = parse_auction_timing(item.get("itemEndDate", ""))
            if hrs_left is not None and 0 <= hrs_left <= auction_hours_left and bids <= max_auction_bids:
                _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
                net_profit, net_margin, _ = calc_flip_metrics(
                    total, avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct
                )
                auc_rows.append({
                    "Off-Peak (2–7 AM ET)": "🌙 Yes" if off_peak else "No",
                    "Time Left": time_left_str,
                    "Title": item.get("title", ""),
                    "Bid + Ship ($)": round(total, 2),
                    "Est. Profit ($)": net_profit,
                    "Net Margin (%)": net_margin,
                    "Bids": bids,
                    "Ends (ET)": et_str,
                    "URL": item.get("itemWebUrl", "")
                })

        if auc_rows:
            st.dataframe(
                pd.DataFrame(auc_rows),
                column_config={
                    "Bid + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Auction"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No low-bid {sr['condition_label']} auctions ending within {auction_hours_left} hours.")

    # TAB 4: Cross-Grade & Raw Spreads
    with tab4:
        spread_rows = []
        for entry in sr["cross_grade_items"]:
            _, _, lowest_total = parse_total_cost(entry["item"], entry["ship"])
            if avg_total_comp > 0:
                diff = (
                    (lowest_total - avg_total_comp)
                    if sr["card_condition"] == "Raw (Ungraded)"
                    else (avg_total_comp - lowest_total)
                )
                diff_display = round(diff, 2)
            else:
                diff_display = None

            spread_col = (
                "Upside vs Raw Comp ($)"
                if sr["card_condition"] == "Raw (Ungraded)"
                else f"Savings vs {sr['condition_label']} Comp ($)"
            )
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
            st.info("No comparable cross-grade or raw listings found for this card and parallel.")

    # TAB 5: Broad Search / Missing Item Specifics
    with tab5:
        broad_rows = []
        for item in sr["broad_items"]:
            _, _, total = parse_total_cost(item, sr["active_fallback_ship"])
            net_profit, net_margin, _ = calc_flip_metrics(
                total, avg_item_comp, is_store=is_ebay_store, promoted_pct=promoted_pct
            )
            broad_rows.append({
                "Title": item.get("title", ""),
                "Buy + Ship ($)": round(total, 2),
                "Est. Profit ($)": net_profit,
                "Net Margin (%)": net_margin,
                "Reason Flagged": "Missing Set Keyword / Short Title",
                "URL": item.get("itemWebUrl", "")
            })
        if broad_rows:
            st.dataframe(
                pd.DataFrame(broad_rows),
                column_config={
                    "Buy + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay Link", display_text="Open Listing"),
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info(f"No poorly titled or missing-specifics {sr['condition_label']} listings flagged.")

    # TAB 6: On-Demand Gem Rate, Pop Report, Grading EV & 3-Year Price History
    with tab6:
        st.caption("Each button below spends **1 CompSniper credit** only when clicked and caches the result for 1 hour.")
        g_col, r_col = st.columns(2)

        # --- Left Half: PSA Gem Rate, Pop Report & Grading EV ---
        with g_col:
            st.markdown("### 🏆 PSA Gem Rate, Pop Report & Grading EV")
            psa_q_input = st.text_input(
                "PSA Catalog Search Query (include brand like Panini/Topps/Bowman)",
                value=sr["default_psa_query"],
                key=f"psa_q_{sr['scan_id']}"
            )

            if st.button("1️⃣ Find Exact PSA Card / Spec ID (1 Credit)", key="btn_psa_search"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
                elif not psa_q_input.strip():
                    st.warning("Enter a PSA Catalog Search Query first.")
                else:
                    try:
                        with st.spinner("Searching PSA catalog (/v1/psa/search)..."):
                            st.session_state["psa_search_data"] = fetch_compsniper_psa_search_cached(
                                COMPSNIPER_API_KEY, psa_q_input
                            )
                    except Exception as e:
                        st.error(str(e))

            selected_spec_from_dropdown = ""
            raw_psa_search = st.session_state.get("psa_search_data")
            if raw_psa_search is not None:
                search_opts = parse_psa_search_options(raw_psa_search)
                if search_opts:
                    labels = [lbl for _, lbl in search_opts]
                    chosen_lbl = st.selectbox(
                        f"Select Exact PSA Spec ({len(search_opts)} matches found):",
                        labels,
                        key=f"psa_spec_pick_{sr['scan_id']}"
                    )
                    selected_spec_from_dropdown = dict((lbl, sid) for sid, lbl in search_opts).get(chosen_lbl, "")
                else:
                    st.warning("No PSA catalog cards matched that query. Try broadening the query (e.g., drop the card number).")
                    with st.expander("🔧 Raw /v1/psa/search JSON (Debug)"):
                        st.json(raw_psa_search)

            psa_spec_id = st.text_input(
                "PSA Spec ID (auto-filled from selector above, or paste manually)",
                value=selected_spec_from_dropdown,
                placeholder="Leave blank to search directly by keyword",
                key=f"psa_spec_{sr['scan_id']}_{selected_spec_from_dropdown}"
            )

            if st.button("2️⃣ Pull PSA Gem Rate & Pop (1 Credit)", key="btn_psa_card"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
                elif not psa_q_input.strip() and not psa_spec_id.strip():
                    st.warning("Enter a PSA Catalog Search Query or a PSA Spec ID first.")
                else:
                    try:
                        with st.spinner("Fetching /v1/psa/card (timeRange=0)..."):
                            raw_psa = fetch_compsniper_psa_card_cached(COMPSNIPER_API_KEY, psa_q_input, psa_spec_id)
                            st.session_state["psa_card_data"] = raw_psa
                    except Exception as e:
                        st.error(str(e))

            raw_psa = st.session_state.get("psa_card_data")
            if raw_psa is not None:
                parsed = parse_psa_card_summary(raw_psa)
                if parsed["matched_title"]:
                    st.info(f"**Matched PSA Card:** {parsed['matched_title']} *(specId: {parsed['matched_spec_id'] or 'N/A'})*")
                elif parsed["total_pop"] is None and parsed["gem_rate"] is None:
                    st.warning(
                        "PSA returned no population record for that direct keyword. "
                        "Click **1️⃣ Find Exact PSA Card / Spec ID** above to pick the exact card from PSA's catalog, "
                        "or inspect the **Raw /v1/psa/card JSON** expander below."
                    )

                k1, k2, k3, k4 = st.columns(4)
                k1.metric("Gem Rate", f"{parsed['gem_rate']:.1f}%" if parsed["gem_rate"] is not None else "N/A")
                k2.metric("PSA 10 Pop", f"{parsed['pop_10']:,}" if parsed["pop_10"] is not None else "N/A")
                k3.metric("PSA 9 Pop", f"{parsed['pop_9']:,}" if parsed["pop_9"] is not None else "N/A")
                k4.metric("Total Graded", f"{parsed['total_pop']:,}" if parsed["total_pop"] is not None else "N/A")

                if parsed["price_rows"]:
                    st.dataframe(
                        pd.DataFrame(parsed["price_rows"]),
                        column_config={
                            "Latest ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "Average ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "Low ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "High ($)": st.column_config.NumberColumn(format="$%.2f"),
                        },
                        hide_index=True,
                        use_container_width=True
                    )

                # Interactive Grading EV Calculator (assumes PSA 9 or 10 outcome)
                st.markdown("#### 🧮 Raw-to-Graded EV Calculator")
                default_gem = min(100.0, max(0.0, float(parsed["gem_rate"] if parsed["gem_rate"] is not None else 45.0)))
                default_psa10 = max(0.0, float(parsed["psa10_est"] or 0.0))
                default_psa9 = max(0.0, float(parsed["psa9_est"] or 0.0))
                default_raw_cost = max(
                    0.0,
                    float(round(
                        avg_total_comp
                        if (sr["card_condition"] == "Raw (Ungraded)" and avg_total_comp > 0)
                        else (parsed["raw_est"] or 0.0),
                        2
                    ))
                )

                ev_c1, ev_c2, ev_c3, ev_c4 = st.columns(4)
                with ev_c1:
                    ev_gem = st.number_input(
                        "Gem Rate (%)", value=default_gem, min_value=0.0, max_value=100.0, step=1.0,
                        key=f"ev_gem_{sr['scan_id']}_{default_gem}"
                    )
                with ev_c2:
                    ev_psa10 = st.number_input(
                        "Est. PSA 10 Sale ($)", value=default_psa10, min_value=0.0, step=5.0,
                        key=f"ev_10_{sr['scan_id']}_{default_psa10}"
                    )
                with ev_c3:
                    ev_psa9 = st.number_input(
                        "Est. PSA 9 Sale ($)", value=default_psa9, min_value=0.0, step=5.0,
                        key=f"ev_9_{sr['scan_id']}_{default_psa9}"
                    )
                with ev_c4:
                    ev_raw_cost = st.number_input(
                        "Raw Buy Cost ($)", value=default_raw_cost, min_value=0.0, step=1.0,
                        key=f"ev_raw_{sr['scan_id']}_{default_raw_cost}"
                    )

                if ev_psa10 > 0 or ev_psa9 > 0:
                    _, _, net10 = calc_flip_metrics(0.0, ev_psa10, is_store=is_ebay_store, promoted_pct=promoted_pct)
                    _, _, net9 = calc_flip_metrics(0.0, ev_psa9, is_store=is_ebay_store, promoted_pct=promoted_pct)
                    gr = ev_gem / 100.0
                    grading_ev_after_fee = (gr * net10) + ((1 - gr) * net9) - psa_grading_fee
                    expected_profit = grading_ev_after_fee - ev_raw_cost
                    st.success(
                        f"**Net Value After Grading Fee (${psa_grading_fee:.2f}):** ${grading_ev_after_fee:.2f} "
                        f"| **Est. Profit vs ${ev_raw_cost:.2f} Raw Cost:** ${expected_profit:.2f} "
                        f"*(simplified 2-outcome PSA 10 / PSA 9 model; PSA 8 or lower reduces real EV)*"
                    )

                if parsed["sample_certs"]:
                    st.caption("Recent certs seen in PSA response (copy into Card Ladder Lookup below): " + ", ".join(parsed["sample_certs"]))

                with st.expander("🔧 Raw /v1/psa/card JSON (Debug)"):
                    st.json(raw_psa)

        # --- Right Half: 3-Year Price History & High/Low Chart ---
        with r_col:
            st.markdown("### 📈 3-Year Sold History & High/Low Chart")
            research_kw = st.text_input(
                "Short Research Keyword (eBay requires every word in title)",
                value=sr["default_research_kw"],
                key=f"res_kw_{sr['scan_id']}",
                help="Keep this short with NO negative '-' terms so titles aren't dropped."
            )
            apply_filter_3y = st.checkbox(
                "Apply current card # & parallel filter to 3Y chart",
                value=True,
                key=f"res_filt_{sr['scan_id']}"
            )
            if st.button("Load 3-Year Price Chart (1 Credit)", key="btn_research"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
                elif not research_kw.strip():
                    st.warning("Enter a Short Research Keyword first.")
                else:
                    try:
                        with st.spinner("Fetching /v1/research/sold (singleUnitOnly=true)..."):
                            raw_res = fetch_compsniper_research_cached(COMPSNIPER_API_KEY, research_kw)
                            st.session_state["research_data"] = raw_res
                    except Exception as e:
                        st.error(str(e))

            raw_res = st.session_state.get("research_data")
            if raw_res is not None:
                res_payload = raw_res.get("data", raw_res) if isinstance(raw_res, dict) else {}
                if not isinstance(res_payload, dict):
                    res_payload = {}
                res_items = res_payload.get("items") or res_payload.get("results") or res_payload.get("sales") or []
                hist_rows = []
                for it in res_items:
                    title = it.get("title", "")
                    if apply_filter_3y and not matches_card_filter(
                        title, sr["card_condition"], sr["target_grade"],
                        sr["parallel_mode"], sr["specific_parallel"],
                        sr["exclude_keywords"], sr["exclude_numbered"],
                        player=sr["player_name"], card_set=sr["set_name"], card_num=sr["card_number"]
                    ):
                        continue
                    price, p_src = extract_comp_price(it)
                    dt = parse_iso_date(it.get("endedAt") or it.get("soldDate") or it.get("date"))
                    if price > 0 and dt:
                        hist_rows.append({
                            "Date": dt.date(),
                            "Price ($)": round(price, 2),
                            "Source": p_src,
                            "Title": title,
                        })

                if hist_rows:
                    df_hist = pd.DataFrame(hist_rows).sort_values("Date")
                    hi = float(df_hist["Price ($)"].max())
                    lo = float(df_hist["Price ($)"].min())
                    med = float(df_hist["Price ($)"].median())
                    cur_ref = avg_item_comp if avg_item_comp > 0 else float(df_hist["Price ($)"].iloc[-1])

                    pct_below_hi = ((hi - cur_ref) / hi * 100) if hi > 0 else 0.0
                    pct_above_lo = ((cur_ref - lo) / lo * 100) if lo > 0 else 0.0

                    h1, h2, h3, h4 = st.columns(4)
                    h1.metric("3Y High", f"${hi:.2f}", f"-{pct_below_hi:.1f}% vs current" if cur_ref else None)
                    h2.metric("3Y Low", f"${lo:.2f}", f"+{pct_above_lo:.1f}% vs current" if cur_ref else None)
                    h3.metric("3Y Median", f"${med:.2f}")
                    h4.metric("Sales Plotted", len(df_hist))

                    chart_df = df_hist.groupby("Date", as_index=False)["Price ($)"].mean().set_index("Date")
                    st.line_chart(chart_df)

                    with st.expander(f"View {len(df_hist)} Historical Sales"):
                        st.dataframe(
                            df_hist.sort_values("Date", ascending=False),
                            column_config={"Price ($)": st.column_config.NumberColumn(format="$%.2f")},
                            hide_index=True,
                            use_container_width=True
                        )
                else:
                    st.info("No matching sales remained after filtering. Try shortening the keyword or unchecking the parallel filter.")

                with st.expander("🔧 Raw /v1/research/sold JSON (Debug)"):
                    st.json(raw_res)

# --- Standalone Card Ladder CL Value & Cert Lookup (Works With or Without a Scan) ---
st.divider()
st.subheader("🪪 Card Ladder CL Value & Slab Cert Lookup (On-Demand)")
st.caption("Look up any slab anytime—each selected endpoint costs **1 CompSniper credit** and is cached for 1 hour.")

cl_c1, cl_c2, cl_c3, cl_c4 = st.columns([2, 1.2, 1.6, 1.6])
with cl_c1:
    cert_input = st.text_input("Certification Number", placeholder="e.g., 85123456").strip()
with cl_c2:
    cert_grader = st.selectbox("Grader", ["PSA", "BGS", "CGC", "SGC"], index=0)
with cl_c3:
    do_cardladder = st.checkbox("Card Ladder CL Value (1 cr)", value=True)
with cl_c4:
    do_psa_cert = st.checkbox("PSA Cert & Pop Higher (1 cr)", value=(cert_grader == "PSA"), disabled=(cert_grader != "PSA"))

if st.button("Run Cert Lookup", key="btn_cert_lookup"):
    if not COMPSNIPER_API_KEY:
        st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
    elif not cert_input:
        st.warning("Enter a Certification Number first.")
    else:
        results = {}
        if do_cardladder:
            try:
                with st.spinner("Fetching /v1/cardladder/cert..."):
                    results["cardladder"] = fetch_compsniper_cardladder_cert_cached(
                        COMPSNIPER_API_KEY, cert_input, cert_grader
                    )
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
            cl_val = clean_float(
                first_not_none(
                    cl_payload.get("value"),
                    cl_payload.get("clValue"),
                    cl_payload.get("estimatedValue"),
                )
            )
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
            st.markdown("#### PSA Cert Verification")
            pc1, pc2, pc3 = st.columns(3)
            pc1.metric("Grade", str(first_not_none(pc.get("grade"), pc.get("cardGrade"), "See JSON")))
            pc2.metric("Pop", str(first_not_none(pc.get("totalPopulation"), pc.get("population"), "See JSON")))
            pc3.metric("Pop Higher", str(first_not_none(pc.get("populationHigher"), pc.get("popHigher"), "See JSON")))
            with st.expander("View Full PSA Cert JSON"):
                st.json(pc_raw)
