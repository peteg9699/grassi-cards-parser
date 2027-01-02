import streamlit as st
import pandas as pd
import requests
import base64
import re
import uuid
import calendar
from collections import Counter
from datetime import datetime, date, timezone, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

try:
    from sniper.sheets_db import SniperSheetsDB
except Exception:
    SniperSheetsDB = None

# --- Page Config ---
st.set_page_config(page_title="Grassi Cards: Deal & Discovery Suite", layout="wide")
st.title("📈 Grassi Cards: Deal Evaluator, Discovery & Flip Hunter")

# --- 1-Stop Quick Links Bar ---
ql1, ql2, ql3, ql4, ql5 = st.columns(5)
with ql1:
    st.link_button("🏪 My eBay Store", "https://www.ebay.com/str/grassicards", use_container_width=True)
with ql2:
    st.link_button("📊 Card Ladder", "https://www.cardladder.com/", use_container_width=True)
with ql3:
    st.link_button("🗂️ CardLuma", "https://cardluma.com/", use_container_width=True)
with ql4:
    st.link_button("🎯 Myibidder", "https://www.myibidder.com/", use_container_width=True)
with ql5:
    st.link_button("⚡ Gixen", "https://www.gixen.com/", use_container_width=True)
st.divider()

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

TITLE_NOISE_WORDS = {
    "psa", "bgs", "sgc", "cgc", "gem", "mint", "mt", "nm", "rc", "rookie",
    "card", "cards", "base", "panini", "topps", "bowman", "upper", "deck",
    "fleer", "donruss", "prizm", "optic", "select", "mosaic", "chrome",
    "football", "baseball", "basketball", "hockey", "soccer", "nfl", "mlb",
    "nba", "nhl", "series", "update", "flagship", "heritage", "finest",
    "stadium", "club", "graded", "slab", "pop", "low", "hot", "invest",
    "hof", "mvp", "super", "bowl", "rare", "clean", "sharp", "qb", "wr",
    "rb", "sp", "ssp", "short", "print", "the", "and", "for", "with",
}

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

WATCHLIST_COLUMNS = [
    "Active", "Strategy", "Player", "Set", "Card #", "Parallel Mode",
    "Specific Parallel", "Hunt Condition", "Hunt Grade", "Est. Exit ($)",
    "Max Buy ($)", "Min Profit %", "Gem Rate (%)", "Notes", "Updated"
]

SHORTLIST_COLUMNS = [
    "Player", "Set", "Card #", "Parallel Mode", "Specific Parallel", "Est. Gem Rate (%)"
]


def get_eastern_tz():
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


@st.cache_resource(ttl=1800)
def _connect_sniper_db(sheet_id):
    return SniperSheetsDB(sheet_id, streamlit_secrets=st.secrets)


def get_sniper_db():
    sheet_id = str(load_secret("GSHEET_ID")).strip()
    if not SniperSheetsDB or not sheet_id:
        return None
    return _connect_sniper_db(sheet_id)


# --- Initialize Session State ---
for state_key in (
    "tab1_data", "tab1_gem_data", "tab1_graded_data", "tab2_alt_data", "tab2_alt_search",
    "tab3_rel_data", "tab3_batch_scores", "tab3_radar_data",
    "tab3_psa_sets", "tab3_psa_set_raw", "tab4_results", "last_quota"
):
    if state_key not in st.session_state:
        st.session_state[state_key] = None

if "watchlist" not in st.session_state:
    st.session_state["watchlist"] = []

if "tab3_shortlist" not in st.session_state:
    st.session_state["tab3_shortlist"] = []

if "t5_refresh_ver" not in st.session_state:
    st.session_state["t5_refresh_ver"] = 0

for inp_k, inp_default in (
    ("top_player", ""),
    ("top_set", ""),
    ("top_card_num", ""),
    ("top_parallel_mode", "Base Only"),
    ("top_specific_parallel", ""),
):
    if inp_k not in st.session_state:
        st.session_state[inp_k] = inp_default


def queue_top_card(player, card_set, card_num="", p_mode="Base Only", spec_par=""):
    """Prefills the shared top card inputs cleanly before rerunning."""
    st.session_state["top_player"] = str(player or "").strip()
    st.session_state["top_set"] = str(card_set or "").strip()
    st.session_state["top_card_num"] = str(card_num or "").strip().lstrip("#")
    st.session_state["top_parallel_mode"] = p_mode if p_mode in ("Base Only", "Specific Parallel", "All Parallels") else "Base Only"
    st.session_state["top_specific_parallel"] = str(spec_par or "").strip()


def normalize_watchlist_df(df):
    if df is None or df.empty:
        return pd.DataFrame(columns=WATCHLIST_COLUMNS)
    out = df.copy()
    for col in WATCHLIST_COLUMNS:
        if col not in out.columns:
            if col == "Active":
                out[col] = True
            elif col in ("Est. Exit ($)", "Max Buy ($)", "Min Profit %", "Gem Rate (%)"):
                out[col] = 0.0
            else:
                out[col] = ""
    out = out[WATCHLIST_COLUMNS]
    out["Active"] = out["Active"].fillna(True).astype(bool)
    for num_col in ("Est. Exit ($)", "Max Buy ($)", "Min Profit %", "Gem Rate (%)"):
        out[num_col] = pd.to_numeric(out[num_col], errors="coerce").fillna(0.0)
    for str_col in (
        "Strategy", "Player", "Set", "Card #", "Parallel Mode",
        "Specific Parallel", "Hunt Condition", "Hunt Grade", "Notes", "Updated"
    ):
        out[str_col] = out[str_col].fillna("").astype(str)
    return out


def normalize_shortlist_df(df):
    if df is None or df.empty:
        return pd.DataFrame(columns=SHORTLIST_COLUMNS)
    out = df.copy()
    for col in SHORTLIST_COLUMNS:
        if col not in out.columns:
            if col == "Est. Gem Rate (%)":
                out[col] = 40.0
            elif col == "Parallel Mode":
                out[col] = "Base Only"
            else:
                out[col] = ""
    out = out[SHORTLIST_COLUMNS]
    out["Est. Gem Rate (%)"] = pd.to_numeric(out["Est. Gem Rate (%)"], errors="coerce").fillna(40.0)
    for str_col in ("Player", "Set", "Card #", "Parallel Mode", "Specific Parallel"):
        out[str_col] = out[str_col].fillna("").astype(str)
    return out


def add_to_watchlist(row_dict):
    wl = list(st.session_state.get("watchlist") or [])
    new_row = {col: row_dict.get(col, "") for col in WATCHLIST_COLUMNS}
    new_row["Active"] = bool(row_dict.get("Active", True))
    new_row["Updated"] = date.today().strftime("%Y-%m-%d")

    key_new = (
        new_row["Strategy"].strip().lower(),
        new_row["Player"].strip().lower(),
        new_row["Set"].strip().lower(),
        new_row["Card #"].strip().lstrip("#").lower(),
        new_row["Hunt Grade"].strip().lower(),
        new_row["Specific Parallel"].strip().lower(),
    )
    replaced = False
    for idx, existing in enumerate(wl):
        key_ex = (
            str(existing.get("Strategy", "")).strip().lower(),
            str(existing.get("Player", "")).strip().lower(),
            str(existing.get("Set", "")).strip().lower(),
            str(existing.get("Card #", "")).strip().lstrip("#").lower(),
            str(existing.get("Hunt Grade", "")).strip().lower(),
            str(existing.get("Specific Parallel", "")).strip().lower(),
        )
        if key_ex == key_new:
            wl[idx] = new_row
            replaced = True
            break
    if not replaced:
        wl.append(new_row)
    st.session_state["watchlist"] = wl
    return replaced


def add_to_shortlist(row_dict):
    sl = list(st.session_state.get("tab3_shortlist") or [])
    new_row = {
        "Player": str(row_dict.get("Player", "")).strip(),
        "Set": str(row_dict.get("Set", "")).strip(),
        "Card #": str(row_dict.get("Card #", "")).strip().lstrip("#"),
        "Parallel Mode": str(row_dict.get("Parallel Mode", "Base Only")).strip() or "Base Only",
        "Specific Parallel": str(row_dict.get("Specific Parallel", "")).strip(),
        "Est. Gem Rate (%)": float(row_dict.get("Est. Gem Rate (%)", 40.0) or 40.0),
    }
    key_new = (
        new_row["Player"].lower(),
        new_row["Set"].lower(),
        new_row["Card #"].lower(),
        new_row["Specific Parallel"].lower(),
    )
    for existing in sl:
        key_ex = (
            str(existing.get("Player", "")).strip().lower(),
            str(existing.get("Set", "")).strip().lower(),
            str(existing.get("Card #", "")).strip().lstrip("#").lower(),
            str(existing.get("Specific Parallel", "")).strip().lower(),
        )
        if key_ex == key_new:
            return False
    sl.append(new_row)
    st.session_state["tab3_shortlist"] = sl
    return True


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


# --- Fee, Postage & Profit Math (Locked-In Store Defaults) ---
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


def calc_ebay_sale_breakdown(sale_price, fee_cfg, is_raw_item=False):
    """
    Full eBay Trading Card fees & net proceeds on total sale amount
    (item price + buyer shipping/handling + estimated 7.5% buyer sales tax):
    - eBay Store (Basic+): 12.35% up to $2,500 per item (2.35% above)
    - Standard: 13.25% up to $7,500 per item (2.35% above)
    - Per-order fee: $0.30 (pre-tax order <= $10) / $0.40 (> $10)
    - Promoted Listings: ad_rate % applied to total sale amount (incl. shipping & buyer tax)
    - Inbound purchase tax: 0% (Florida resale inventory)
    """
    if sale_price is None or sale_price <= 0:
        return {
            "fvf": 0.0, "per_order": 0.0, "promoted": 0.0,
            "total_fees": 0.0, "net_proceeds": 0.0, "fee_basis": 0.0,
            "buyer_ship_charged": 0.0, "actual_postage": 0.0,
        }

    is_store = bool(fee_cfg.get("is_store", True))
    promoted_pct = float(fee_cfg.get("promoted_pct", 2.0))
    buyer_pays_shipping = bool(fee_cfg.get("buyer_pays_shipping", True))
    handling_fee = float(fee_cfg.get("handling_fee", 2.0))
    sales_tax_pct = float(fee_cfg.get("sales_tax_pct", 7.5))

    if is_raw_item and sale_price <= 20.0:
        actual_postage = float(fee_cfg.get("outbound_raw_postage", 1.25))
    else:
        actual_postage = float(fee_cfg.get("outbound_slab_postage", 7.00))

    buyer_ship_charged = (actual_postage + handling_fee) if buyer_pays_shipping else handling_fee
    pre_tax_total = sale_price + buyer_ship_charged
    est_tax = pre_tax_total * (sales_tax_pct / 100.0)
    fee_basis = pre_tax_total + est_tax

    threshold = 2500.0 if is_store else 7500.0
    rate = 0.1235 if is_store else 0.1325
    fvf = (min(fee_basis, threshold) * rate) + (max(0.0, fee_basis - threshold) * 0.0235)
    per_order = 0.30 if pre_tax_total <= 10.0 else 0.40
    promoted = fee_basis * (promoted_pct / 100.0)
    total_fees = fvf + per_order + promoted

    net_proceeds = pre_tax_total - total_fees - actual_postage

    return {
        "fvf": round(fvf, 2),
        "per_order": round(per_order, 2),
        "promoted": round(promoted, 2),
        "total_fees": round(total_fees, 2),
        "net_proceeds": round(net_proceeds, 2),
        "fee_basis": round(fee_basis, 2),
        "buyer_ship_charged": round(buyer_ship_charged, 2),
        "actual_postage": round(actual_postage, 2),
    }


def _raw_net_proceeds(sale_price, fee_cfg, is_raw_item=False):
    """Unrounded net proceeds for exact numerical root-finding across eBay fee tiers."""
    if sale_price <= 0:
        return 0.0
    is_store = bool(fee_cfg.get("is_store", True))
    promoted_pct = float(fee_cfg.get("promoted_pct", 2.0))
    buyer_pays_shipping = bool(fee_cfg.get("buyer_pays_shipping", True))
    handling_fee = float(fee_cfg.get("handling_fee", 2.0))
    sales_tax_pct = float(fee_cfg.get("sales_tax_pct", 7.5))

    if is_raw_item and sale_price <= 20.0:
        actual_postage = float(fee_cfg.get("outbound_raw_postage", 1.25))
    else:
        actual_postage = float(fee_cfg.get("outbound_slab_postage", 7.00))

    buyer_ship_charged = (actual_postage + handling_fee) if buyer_pays_shipping else handling_fee
    pre_tax_total = sale_price + buyer_ship_charged
    fee_basis = pre_tax_total * (1.0 + (sales_tax_pct / 100.0))

    threshold = 2500.0 if is_store else 7500.0
    rate = 0.1235 if is_store else 0.1325
    fvf = (min(fee_basis, threshold) * rate) + (max(0.0, fee_basis - threshold) * 0.0235)
    per_order = 0.30 if pre_tax_total <= 10.0 else 0.40
    promoted = fee_basis * (promoted_pct / 100.0)
    return pre_tax_total - fvf - per_order - promoted - actual_postage


def solve_required_exit_price(buy_cost, target_pct, fee_cfg, profit_basis="ROI", is_raw_item=False):
    """
    Solves for the exact eBay sale price needed to achieve target_pct as either:
    - ROI:        (Net Proceeds - Buy Cost) / Buy Cost >= target_pct / 100
    - Net Margin: (Net Proceeds - Buy Cost) / Exit Price >= target_pct / 100
    Handles the $2,500 Store FVF drop and $10 per-order fee step cleanly.
    """
    if buy_cost is None or buy_cost <= 0:
        return None
    t = max(0.0, float(target_pct)) / 100.0

    def gap(exit_p):
        net_p = _raw_net_proceeds(exit_p, fee_cfg, is_raw_item=is_raw_item)
        if profit_basis == "ROI":
            return (net_p - buy_cost) - (buy_cost * t)
        return (net_p - buy_cost) - (exit_p * t)

    lo = 0.01
    hi = max(1000.0, buy_cost * 20.0)
    for _ in range(12):
        if gap(hi) >= 0:
            break
        hi *= 2.0
    if gap(hi) < 0:
        return None

    for _ in range(64):
        mid = (lo + hi) / 2.0
        if gap(mid) >= 0:
            hi = mid
        else:
            lo = mid

    return round(hi, 2)


def calc_flip_metrics(buy_cost, exit_price, fee_cfg, is_raw_item=False):
    if exit_price is None or exit_price <= 0:
        return None, None, 0.0
    bd = calc_ebay_sale_breakdown(exit_price, fee_cfg, is_raw_item=is_raw_item)
    net_proceeds = bd["net_proceeds"]
    net_profit = net_proceeds - buy_cost
    net_margin = (net_profit / exit_price) * 100.0
    return round(net_profit, 2), round(net_margin, 1), round(net_proceeds, 2)


def calc_max_buy_for_target(exit_price, target_pct, fee_cfg, profit_basis="Net Margin", is_raw_item=False):
    if exit_price is None or exit_price <= 0:
        return 0.0
    _, _, net_proceeds = calc_flip_metrics(0.0, exit_price, fee_cfg, is_raw_item=is_raw_item)
    if profit_basis == "ROI":
        return max(0.0, round(net_proceeds / (1.0 + (target_pct / 100.0)), 2))
    return max(0.0, round(net_proceeds - (exit_price * (target_pct / 100.0)), 2))


def calc_grading_economics(raw_buy, all_in_grade_cost, gem_rate_pct, psa10_exit, psa9_exit, fee_cfg, target_margin_pct):
    """Computes 2-outcome PSA 10 / PSA 9 EV economics, Break-Even Gem Rate, PSA 9 recovery %, and Max Raw Buy."""
    total_cost = raw_buy + all_in_grade_cost
    _, _, net10 = calc_flip_metrics(0.0, psa10_exit, fee_cfg, is_raw_item=False)
    _, _, net9 = calc_flip_metrics(0.0, psa9_exit, fee_cfg, is_raw_item=False)

    profit_if_10 = round(net10 - total_cost, 2)
    profit_if_9 = round(net9 - total_cost, 2)
    psa9_recovery_pct = round((net9 / total_cost) * 100.0, 1) if total_cost > 0 else 0.0

    gr = max(0.0, min(1.0, gem_rate_pct / 100.0))
    ev_gross = (gr * psa10_exit) + ((1.0 - gr) * psa9_exit)
    ev_net_proceeds = (gr * net10) + ((1.0 - gr) * net9)
    ev_profit = round(ev_net_proceeds - total_cost, 2)
    ev_margin = round((ev_profit / ev_gross) * 100.0, 1) if ev_gross > 0 else 0.0

    max_raw_buy = max(
        0.0,
        round(ev_net_proceeds - all_in_grade_cost - (ev_gross * (target_margin_pct / 100.0)), 2)
    )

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
        "ev_gross": round(ev_gross, 2),
        "profit_if_10": profit_if_10,
        "profit_if_9": profit_if_9,
        "psa9_recovery_pct": psa9_recovery_pct,
        "ev_profit": ev_profit,
        "ev_margin": ev_margin,
        "be_gem": be_gem,
        "target_gem": target_gem,
        "max_raw_buy": max_raw_buy,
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
    """Builds a CompSniper /v1/scrape or eBay Browse API search query."""
    parts = []
    if player and player.strip():
        parts.append(player.strip())
    if card_set and card_set.strip():
        parts.append(card_set.strip())
    if card_num and card_num.strip():
        parts.append(card_num.strip().lstrip("#").strip())
    if mode == "Specific Parallel" and specific_parallel and specific_parallel.strip():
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

    if mode == "Specific Parallel" and specific_parallel and specific_parallel.strip():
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
            if "silver" not in protected_lower and re.search(r"silver|silvr|siver", full_text, re.IGNORECASE):
                return False

            for pat in EXTRA_BASE_PARALLEL_PATTERNS:
                if not re.search(pat, protected_lower, re.IGNORECASE) and re.search(pat, full_text, re.IGNORECASE):
                    return False

            set_prizm_cnt = len(re.findall(r"\bprizms?\b", card_set, re.IGNORECASE))
            is_panini_chrome = bool(re.search(r"\b(prizm|select|mosaic|optic)\b", card_set, re.IGNORECASE))
            if set_prizm_cnt > 0 or is_panini_chrome:
                cleaned_p = re.sub(r"\b(?:base\s+prizms?|prizms?\s+base)\b", "base", title, flags=re.IGNORECASE)
                if len(re.findall(r"\bprizms?\b", cleaned_p, re.IGNORECASE)) > set_prizm_cnt:
                    return False

            set_mosaic_cnt = len(re.findall(r"\bmosaics?\b", card_set, re.IGNORECASE))
            if set_mosaic_cnt > 0:
                cleaned_m = re.sub(r"\b(?:base\s+mosaics?|mosaics?\s+base)\b", "base", title, flags=re.IGNORECASE)
                if len(re.findall(r"\bmosaics?\b", cleaned_m, re.IGNORECASE)) > set_mosaic_cnt:
                    return False
    return True


def matches_grade_condition(title, hunt_condition, hunt_grade=""):
    if not title:
        return False
    is_raw_hype = any(re.search(pat, title, re.IGNORECASE) for pat in RAW_HYPE_PATTERNS)

    if hunt_condition == "Raw (Ungraded)":
        for g_word in RAW_GRADING_EXCLUDES:
            if re.search(rf"\b{re.escape(g_word)}\b", title, re.IGNORECASE):
                return False
        return True

    if is_raw_hype:
        return False
    if hunt_grade and hunt_grade.strip():
        parts = [re.escape(p) for p in hunt_grade.strip().split()]
        pat = r"\b" + r"\s*".join(parts) + r"\b(?!\.\d)"
        return bool(re.search(pat, title, re.IGNORECASE))
    return True


def classify_condition_bucket(title):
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


# --- Title Card-# & Player Hint Extractors (For Tab 3 Release Screener) ---
def extract_card_num_from_title(title):
    if not title:
        return ""
    cleaned = re.sub(r"\b(?:psa|bgs|sgc|cgc)\s*\d+(?:\.\d+)?\b", " ", title, flags=re.IGNORECASE)
    cleaned = re.sub(r"/\d+\b", " ", cleaned)
    m_hash = re.search(r"#\s*([A-Za-z]{0,4}-?\d{1,4}[A-Za-z]?)\b", cleaned)
    if m_hash:
        return m_hash.group(1).upper()
    m_no = re.search(r"\b(?:no\.?|card)\s*#?\s*([A-Za-z]{0,4}-?\d{1,4}[A-Za-z]?)\b", cleaned, re.IGNORECASE)
    if m_no:
        return m_no.group(1).upper()
    return ""


def extract_player_hint_from_title(title, query_str=""):
    if not title:
        return ""
    q_words = set(re.findall(r"[a-z0-9]+", query_str.lower()))
    s = re.sub(r"\b(?:psa|bgs|sgc|cgc)\s*\d+(?:\.\d+)?\b", " ", title, flags=re.IGNORECASE)
    s = re.sub(r"#\s*[A-Za-z0-9-]+", " ", s)
    s = re.sub(r"\b(?:19|20)\d{2}(?:-\d{2,4})?\b", " ", s)
    tokens = re.findall(r"[A-Za-z][A-Za-z'.-]*", s)
    kept = []
    for tok in tokens:
        low = tok.lower().strip(".-")
        if len(low) <= 1 or low in TITLE_NOISE_WORDS or low in q_words:
            continue
        kept.append(tok)
        if len(kept) >= 3:
            break
    return " ".join(kept) if kept else title[:35].strip()


def extract_year_set_hint(title, player_query=""):
    if not title:
        return ""
    yr_m = re.search(r"\b((?:19|20)\d{2}(?:-\d{2})?)\b", title)
    yr = yr_m.group(1) if yr_m else ""
    p_words = set(re.findall(r"[a-z]+", player_query.lower()))
    s = re.sub(r"\b(?:psa|bgs|sgc|cgc)\s*\d+(?:\.\d+)?\b", " ", title, flags=re.IGNORECASE)
    s = re.sub(r"#\s*[A-Za-z0-9-]+", " ", s)
    s = re.sub(r"\b(?:19|20)\d{2}(?:-\d{2,4})?\b", " ", s)
    tokens = re.findall(r"[A-Za-z]+", s)
    set_words = []
    for tok in tokens:
        low = tok.lower()
        if low in p_words or low in ("rc", "rookie", "card", "gem", "mint", "mt", "base", "graded"):
            continue
        set_words.append(tok)
        if len(set_words) >= 3:
            break
    return f"{yr} {' '.join(set_words)}".strip()


# --- CompSniper Cached API Calls (Strict count=240 on /v1/scrape) ---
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


@st.cache_data(ttl=86400)
def fetch_psa_sets_cached(api_key, keyword, year=""):
    params = {"keyword": keyword.strip()}
    if year and str(year).strip():
        params["year"] = str(year).strip()
    return compsniper_get(api_key, "/v1/psa/sets", params, timeout=25)


@st.cache_data(ttl=86400)
def fetch_psa_set_cached(api_key, heading_id):
    return compsniper_get(api_key, "/v1/psa/set", {"headingId": str(heading_id).strip()}, timeout=120)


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


# --- eBay Browse API Helpers (Free — 0 CompSniper Credits) ---
@st.cache_data(ttl=6000)
def get_ebay_oauth_token(app_id, cert_id):
    url = "https://api.ebay.com/identity/v1/oauth2/token"
    creds = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {creds}",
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


def parse_live_total_cost(item, fallback_ship):
    price = clean_float(item.get("price", {}).get("value"), 0.0)
    ship_opts = item.get("shippingOptions", [])
    if ship_opts and "shippingCost" in ship_opts[0]:
        shipping = clean_float(ship_opts[0]["shippingCost"].get("value"), fallback_ship)
    else:
        shipping = fallback_ship
    return round(price, 2), round(shipping, 2), round(price + shipping, 2)


# --- Response Parsers ---
def parse_scrape_buckets(
    raw_data, fallback_raw_ship, fallback_slab_ship, mode, specific_parallel,
    exclude_csv, exclude_numbered, player, card_set, card_num
):
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []
    buckets = {"RAW": [], "PSA 10": [], "PSA 9": []}
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)
    psa10_30d = 0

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
        if bucket == "PSA 10" and sold_dt and sold_dt >= cutoff_30d:
            psa10_30d += 1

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

    return cleaned_buckets, len(items), outliers_removed, psa10_30d


def parse_single_grade_comps(
    raw_data, target_grade_str, fallback_slab_ship, mode, specific_parallel,
    exclude_csv, exclude_numbered, player, card_set, card_num
):
    """Extracts trimmed recent sold comps for any single graded slab (e.g., PSA 10, PSA 9, BGS 9.5, SGC 10)."""
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)
    matched = []
    sales_30d = 0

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
        if not matches_grade_condition(title, "Graded", target_grade_str):
            continue

        price, p_src = extract_comp_price(item)
        if price <= 0:
            continue

        raw_ship = item.get("shippingPrice") if item.get("shippingPrice") is not None else item.get("shipping")
        ship = clean_float(raw_ship, default=fallback_slab_ship)
        sold_dt = parse_iso_date(item.get("endedAt") or item.get("soldDate") or item.get("date"))
        if sold_dt and sold_dt >= cutoff_30d:
            sales_30d += 1

        matched.append({
            "Date": sold_dt.strftime("%Y-%m-%d") if sold_dt else "N/A",
            "Price Source": p_src,
            "Title": title,
            "Sold Price ($)": round(price, 2),
            "Shipping ($)": round(ship, 2),
            "Total ($)": round(price + ship, 2),
            "URL": item.get("url") or item.get("itemWebUrl") or None,
        })

    filtered_m, dropped_cnt = filter_suspected_parallels(matched)
    tagged = tag_initial_outliers(filtered_m)
    return tagged, len(items), dropped_cnt, sales_30d


def parse_release_liquidity_240(
    raw_data, scope_mode, query_text, p_mode, spec_parallel, exclude_csv,
    exclude_numbered, min_price, max_price, min_sales, fee_cfg
):
    payload = raw_data.get("data", raw_data) if isinstance(raw_data, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("results") or payload.get("listings") or []
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)

    is_release_mode = scope_mode.startswith("Single Release")
    groups = {}
    kept_sales = 0

    for item in items:
        if str(item.get("matchQuality", "")).strip().lower() == "similar":
            continue
        title = item.get("title", "")
        subtitle = item.get("subtitle") or ""

        if not matches_card_identity(
            title, p_mode, spec_parallel, exclude_csv, exclude_numbered,
            player="" if is_release_mode else query_text,
            card_set=query_text if is_release_mode else "",
            card_num="",
            subtitle=subtitle,
        ):
            continue

        if classify_condition_bucket(title) != "PSA 10":
            continue

        price, _ = extract_comp_price(item)
        if price < min_price or price > max_price:
            continue

        sold_dt = parse_iso_date(item.get("endedAt") or item.get("soldDate") or item.get("date"))
        c_num = extract_card_num_from_title(title)

        if is_release_mode:
            hint_player = extract_player_hint_from_title(title, query_text)
            hint_set = query_text.strip()
            g_key = f"#{c_num}" if c_num else hint_player.lower()
        else:
            hint_player = query_text.strip()
            hint_set = extract_year_set_hint(title, query_text)
            g_key = f"{hint_set.lower()}|#{c_num}" if c_num else hint_set.lower()

        if not g_key:
            continue

        kept_sales += 1
        if g_key not in groups:
            groups[g_key] = {
                "card_num": c_num,
                "players": Counter(),
                "sets": Counter(),
                "prices": [],
                "dates": [],
                "sales_30d": 0,
                "sample_title": title,
            }
        g = groups[g_key]
        g["players"][hint_player] += 1
        g["sets"][hint_set] += 1
        g["prices"].append(price)
        if sold_dt:
            g["dates"].append(sold_dt.date())
            if sold_dt >= cutoff_30d:
                g["sales_30d"] += 1

    rows = []
    for _, g in groups.items():
        cnt = len(g["prices"])
        if cnt < min_sales:
            continue
        med_p = round(float(pd.Series(g["prices"]).median()), 2)
        bd = calc_ebay_sale_breakdown(med_p, fee_cfg, is_raw_item=False)
        top_player = g["players"].most_common(1)[0][0] if g["players"] else ""
        top_set = g["sets"].most_common(1)[0][0] if g["sets"] else ""
        latest_dt = max(g["dates"]).strftime("%Y-%m-%d") if g["dates"] else "N/A"
        rows.append({
            "Pick": False,
            "Card #": g["card_num"],
            "Player": top_player,
            "Set": top_set,
            "PSA 10 Sales": cnt,
            "30d Sales": g["sales_30d"],
            "Median PSA 10 ($)": med_p,
            "Low ($)": round(min(g["prices"]), 2),
            "High ($)": round(max(g["prices"]), 2),
            "Est. PSA 10 Net ($)": bd["net_proceeds"],
            "Latest": latest_dt,
            "Sample Title": g["sample_title"],
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by=["PSA 10 Sales", "Median PSA 10 ($)"], ascending=[False, False]).reset_index(drop=True)
    return df, len(items), kept_sales


def parse_gem_rate_response(raw_data, source_kind="cert"):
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


def parse_psa_sets_list(raw_sets):
    payload = raw_sets.get("data", raw_sets) if isinstance(raw_sets, dict) else {}
    items = payload if isinstance(payload, list) else (
        payload.get("sets") or payload.get("items") or payload.get("results") or []
    )
    out = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            hid = str(first_not_none(it.get("headingId"), it.get("id"), it.get("setId"), "")).strip()
            if not hid:
                url_str = str(it.get("populationUrl") or it.get("url") or "")
                m = re.search(r"/(\d+)/?$", url_str)
                hid = m.group(1) if m else ""
            if not hid:
                continue
            name = str(first_not_none(it.get("name"), it.get("setName"), it.get("description"), f"Set {hid}")).strip()
            yr = str(it.get("year") or "").strip()
            full_name = f"{yr} {name}".strip() if (yr and yr not in name) else name
            cnt = first_not_none(it.get("cardCount"), it.get("totalCards"), it.get("totalGraded"))
            cnt_txt = f" | {cnt:,} items" if isinstance(cnt, (int, float)) else ""
            out.append((hid, f"{full_name}{cnt_txt} (headingId: {hid})", full_name))
    return out


def parse_psa_set_cards(raw_set, set_name_hint="", base_only=True, min_pop=100, min_gem_pct=40.0):
    payload = raw_set.get("data", raw_set) if isinstance(raw_set, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    set_title = str(first_not_none(payload.get("name"), payload.get("setName"), set_name_hint, "")).strip()
    cards = payload.get("cards") or payload.get("items") or payload.get("results") or []

    protected_words = set(re.findall(r"\b\w+\b", set_title.lower()))
    active_excludes = [
        w for w in PSA_SET_PARALLEL_EXCLUDES
        if w not in protected_words and not re.search(rf"\b{re.escape(w)}\b", set_title.lower())
    ]

    rows = []
    for c in cards:
        if not isinstance(c, dict):
            continue
        desc = str(first_not_none(c.get("description"), c.get("subject"), c.get("name"), c.get("player"), "")).strip()
        variety = str(first_not_none(c.get("variety"), c.get("parallel"), "")).strip()
        full_desc = f"{desc} {variety}".strip()
        c_num = str(first_not_none(c.get("cardNumber"), c.get("number"), "")).lstrip("#").strip()

        if base_only:
            if variety and variety.lower() not in ("base", "none"):
                continue
            if re.search(r"(?:/|\bout of\s*)\d+", full_desc, re.IGNORECASE):
                continue
            if any(re.search(rf"\b{re.escape(w)}\b", full_desc, re.IGNORECASE) for w in active_excludes):
                continue

        grades = c.get("grades") or c.get("population") or {}
        pop_10 = clean_float(first_not_none(c.get("psa10"), c.get("grade10"), c.get("pop10")))
        total_pop = clean_float(first_not_none(c.get("total"), c.get("totalGraded"), c.get("totalPop")))

        if isinstance(grades, dict):
            if pop_10 is None:
                pop_10 = clean_float(first_not_none(grades.get("10"), grades.get("psa10"), grades.get("PSA 10"), grades.get("grade10")))
            if total_pop is None:
                total_pop = clean_float(first_not_none(grades.get("total"), grades.get("totalGraded")))
        elif isinstance(grades, list):
            for entry in grades:
                if isinstance(entry, dict) and str(entry.get("grade", "")).lower().replace("psa", "").strip() == "10":
                    pop_10 = clean_float(first_not_none(entry.get("count"), entry.get("pop"), entry.get("population")))
                    break

        gem_rate = clean_float(first_not_none(c.get("gemRate"), c.get("psa10GemRate")))
        if gem_rate is not None and 0 < gem_rate <= 1.0:
            gem_rate *= 100.0
        elif gem_rate is None and pop_10 is not None and total_pop is not None and total_pop > 0:
            gem_rate = (pop_10 / total_pop) * 100.0

        if total_pop is None or total_pop < min_pop:
            continue
        if gem_rate is None or gem_rate < min_gem_pct:
            continue

        rows.append({
            "Set": set_title,
            "Card #": c_num,
            "Card / Player": desc,
            "Total Pop": int(total_pop),
            "PSA 10 Pop": int(pop_10) if pop_10 is not None else 0,
            "Gem Rate (%)": round(gem_rate, 1),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by=["Total Pop", "Gem Rate (%)"], ascending=[False, False]).reset_index(drop=True)
    return df, set_title, len(cards)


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
# --- Sidebar: Credentials, Store Fees, Shipping & Watchlist Sync ---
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
    st.header("🔑 eBay Browse API (Tabs 3C & 4 — Free)")
    EBAY_APP_ID = st.text_input(
        "eBay App ID (Client ID)", value=load_secret("EBAY_APP_ID"), type="password"
    ).strip()
    EBAY_CERT_ID = st.text_input(
        "eBay Cert ID (Client Secret)", value=load_secret("EBAY_CERT_ID"), type="password"
    ).strip()

    st.divider()
    st.header("💰 eBay Store Fee & Shipping Model")
    ebay_fee_tier = st.selectbox(
        "eBay Trading Card Fee Tier",
        [
            "eBay Store (12.35% up to $2,500)",
            "Standard (13.25% up to $7,500)"
        ],
        index=0,
        help="2.35% above threshold; plus $0.30/order (<= $10) or $0.40/order (> $10)."
    )
    is_ebay_store = ebay_fee_tier.startswith("eBay Store")

    promoted_pct = st.slider(
        "Promoted Listings Ad Rate (%)",
        min_value=0.0, max_value=15.0, value=2.0, step=0.5,
        help="Applied by eBay to total sale amount (item + shipping/handling + buyer sales tax)."
    )

    shipping_mode_choice = st.radio(
        "Outbound Shipping Model",
        [
            "Buyer pays shipping + handling",
            "Seller pays postage (flat handling only)"
        ],
        index=0,
        help="Default assumes buyer pays $7 label + $2 handling. Switch if you absorb postage and only charge $2 handling."
    )
    buyer_pays_shipping = shipping_mode_choice.startswith("Buyer pays")

    outbound_slab_postage = st.number_input(
        "Tracked Shipping Label ($)", min_value=0.0, value=7.00, step=0.25,
        help="Actual outbound tracked shipping label cost."
    )
    handling_fee = st.number_input(
        "Handling Fee Charged ($)", min_value=0.0, value=2.00, step=0.50
    )
    outbound_raw_postage = st.number_input(
        "Raw Card Label <= $20 ($)", min_value=0.0, value=1.25, step=0.25,
        help="Actual eBay Standard Envelope cost for low-end raw cards."
    )
    est_buyer_tax_pct = st.number_input(
        "Est. Buyer Sales Tax (%)", min_value=0.0, max_value=15.0, value=7.5, step=0.5,
        help="eBay calculates FVF and Promoted Listings on buyer sales tax (~7.5% U.S. avg). Your own resale purchases are modeled at 0% tax."
    )
    target_margin_pct = st.slider(
        "Eval Target Net Margin (Tabs 1–3, %)", min_value=5, max_value=40, value=15, step=1,
        help="Default 15% for grading & channel evaluations (Tab 4 live hunter has its own 10% floor)."
    )

    st.divider()
    st.header("📋 Watchlist Sync")
    wl_count = len(st.session_state.get("watchlist") or [])
    st.caption(f"Cards currently in Watchlist: **{wl_count}**")

    uploaded_wl = st.file_uploader("Upload Watchlist CSV", type=["csv"], key="wl_uploader")
    if uploaded_wl is not None:
        try:
            df_up = normalize_watchlist_df(pd.read_csv(uploaded_wl))
            if st.button("Load Uploaded CSV into Watchlist", key="btn_apply_wl_csv"):
                st.session_state["watchlist"] = df_up.to_dict(orient="records")
                st.success(f"Loaded {len(df_up)} card(s).")
                st.rerun()
        except Exception as e:
            st.error(f"CSV error: {e}")

    df_wl_dl = normalize_watchlist_df(pd.DataFrame(st.session_state.get("watchlist") or []))
    st.download_button(
        "⬇️ Download Watchlist CSV",
        data=df_wl_dl.to_csv(index=False).encode("utf-8"),
        file_name="grassi_cards_watchlist.csv",
        mime="text/csv",
        use_container_width=True,
    )

    st.caption("☁️ **Google Sheets Watchlist Sync**")
    gs_col1, gs_col2 = st.columns(2)
    with gs_col1:
        if st.button("⬇️ Load Sheet", key="btn_gs_load_wl", use_container_width=True):
            try:
                db_wl = get_sniper_db()
                if db_wl is None:
                    st.warning("Configure GSHEET_ID & Service Account in Streamlit Secrets first.")
                else:
                    rows_wl = db_wl.load_watchlist()
                    st.session_state["watchlist"] = normalize_watchlist_df(pd.DataFrame(rows_wl)).to_dict(orient="records")
                    st.success(f"Loaded {len(rows_wl)} card(s).")
                    st.rerun()
            except Exception as e:
                st.error(f"Sheet load failed: {e}")
    with gs_col2:
        if st.button("⬆️ Save Sheet", key="btn_gs_save_wl", use_container_width=True):
            try:
                db_wl = get_sniper_db()
                if db_wl is None:
                    st.warning("Configure GSHEET_ID & Service Account in Streamlit Secrets first.")
                else:
                    df_save = normalize_watchlist_df(pd.DataFrame(st.session_state.get("watchlist") or []))
                    db_wl.save_watchlist(df_save.to_dict(orient="records"))
                    st.success(f"Saved {len(df_save)} card(s) to Google Sheet!")
            except Exception as e:
                st.error(f"Sheet save failed: {e}")

    st.divider()
    st.header("📦 Fallback Comp Shipping")
    fallback_slab_ship = st.number_input("Comp Fallback Slab Shipping ($)", value=6.00, step=0.50)
    fallback_raw_ship = st.number_input("Comp Fallback Raw Shipping ($)", value=1.50, step=0.50)

FEE_CFG = {
    "is_store": is_ebay_store,
    "promoted_pct": promoted_pct,
    "buyer_pays_shipping": buyer_pays_shipping,
    "handling_fee": handling_fee,
    "outbound_slab_postage": outbound_slab_postage,
    "outbound_raw_postage": outbound_raw_postage,
    "sales_tax_pct": est_buyer_tax_pct,
}

fee_tier_lbl = "12.35% eBay Store" if is_ebay_store else "13.25% Standard"
ship_mode_lbl = (
    f"buyer pays ${outbound_slab_postage:.2f} label + ${handling_fee:.2f} handling"
    if buyer_pays_shipping
    else f"seller pays ${outbound_slab_postage:.2f} label, ${handling_fee:.2f} flat handling"
)
FEE_SUMMARY_CAPTION = (
    f"Fees modeled: {fee_tier_lbl} FVF + {promoted_pct:.1f}% Promoted on total sale "
    f"(item + {ship_mode_lbl} + {est_buyer_tax_pct:.1f}% est. buyer tax) + $0.30/$0.40 order fee | 0% inbound purchase tax."
)

# =====================================================================
# --- Top Shared Card Input Bar ---
# =====================================================================
c1, c2, c3, c4 = st.columns([2, 2, 1.2, 1.8])
with c1:
    player_name = st.text_input("Player Name", key="top_player", placeholder="e.g., Joe Burrow")
with c2:
    set_name = st.text_input("Set Name", key="top_set", placeholder="e.g., 2020 Prizm")
with c3:
    card_number = st.text_input("Card # (Optional)", key="top_card_num", placeholder="e.g., 307 or 99")
with c4:
    parallel_mode = st.selectbox("Parallel Filter", ["Base Only", "Specific Parallel", "All Parallels"], key="top_parallel_mode")

specific_parallel = ""
if parallel_mode == "Specific Parallel":
    specific_parallel = st.text_input("Target Parallel Keyword", key="top_specific_parallel", placeholder="e.g., Silver, Mojo, Blue Refractor")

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
# --- Main 5-Tab Suite ---
# =====================================================================
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "💎 Tab 1: Deal Evaluator (Raw→PSA & Graded Buy-Now)",
    "📈 Tab 2: 2-Year Channel & 3–6 Mo Outlook",
    "🔭 Tab 3: Grading Discovery & Liquidity",
    "🎯 Tab 4: Live BIN & Auction Flip Hunter (Free)",
    "🤖 Tab 5: Auto-Sniper Queue (Myibidder / Gixen)"
])

# =====================================================================
# TAB 1: RAW-TO-PSA GRADING CHECK + GRADED CARD BUY-NOW EVALUATOR
# =====================================================================
with tab1:
    t1_mode = st.radio(
        "Evaluation Mode",
        ["💎 Buy Raw → Grade PSA", "🏷️ Buy Graded Slab → Flip Now"],
        horizontal=True,
        key="t1_mode_switch"
    )
    st.divider()

    # -----------------------------------------------------------------
    # MODE A: BUY RAW -> GRADE PSA
    # -----------------------------------------------------------------
    if t1_mode.startswith("💎"):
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
                        buckets, raw_count, outliers_removed, psa10_30d = parse_scrape_buckets(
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
                            "psa10_30d": psa10_30d,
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
            outlier_note = f" | Auto-dropped **{total_out_dropped}** suspected parallel outlier(s)" if total_out_dropped > 0 else ""
            st.caption(
                f"Scanned **{t1['raw_scanned']}** recent sales | PSA 10 30-day velocity: **{t1.get('psa10_30d', 0)}** sales"
                f"{outlier_note} | Query: `{t1['query']}`"
            )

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
                        st.caption(f"Filtered out **{dropped_here}** severe price outlier(s) (>1.65x or <0.45x median) before taking latest 10.")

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
                                    fb_buckets, _, fb_outliers, fb_p10_30d = parse_scrape_buckets(
                                        fb_json, fallback_raw_ship, fallback_slab_ship,
                                        t1["parallel_mode"], t1["specific_parallel"],
                                        t1["exclude_keywords"], t1["exclude_numbered"],
                                        t1["player"], t1["set_name"], t1["card_number"]
                                    )
                                    t1["buckets"][bucket_key] = fb_buckets[bucket_key]
                                    if bucket_key == "PSA 10":
                                        t1["psa10_30d"] = fb_p10_30d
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
                    help="0% purchase tax applied. Adjust to the actual raw listing price you are eyeing."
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
                    help="Enter GemRate's PSA 10 % (subtract 5-15 pts for unseen online raw; cap at 65-75% in-hand)."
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
                    FEE_CFG, target_margin_pct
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
                        f"Break-Even Gem Rate: **{be_gem_str}** | Max Raw Buy: **${econ['max_raw_buy']:.2f}** | "
                        f"Est. Back: **{est_back_min.strftime('%b %d')}–{est_back_max.strftime('%b %d, %Y')}**"
                    )
                else:
                    st.warning(
                        f"🟡 **BORDERLINE — Positive EV but Below {target_margin_pct}% Target** | "
                        f"Est. EV Profit **${econ['ev_profit']:+.2f}** ({econ['ev_margin']:.1f}% margin) | "
                        f"Break-Even Gem Rate: **{be_gem_str}**{target_gem_note} | Max Raw Buy for {target_margin_pct}%: **${econ['max_raw_buy']:.2f}**."
                    )

                k1, k2, k3, k4, k5 = st.columns(5)
                k1.metric("All-In Cost", f"${econ['total_cost']:.2f}", f"Raw ${raw_buy_cost:.2f} + Grade ${all_in_grade:.2f}")
                k2.metric("If PSA 10 (Net)", f"${econ['profit_if_10']:+.2f}", f"Net proceeds ${econ['net10']:.2f}")
                k3.metric("If PSA 9 (Net)", f"${econ['profit_if_9']:+.2f}", f"Recovers {econ['psa9_recovery_pct']:.0f}% of cost")
                k4.metric("Expected Value (EV)", f"${econ['ev_profit']:+.2f}", f"{econ['ev_margin']:+.1f}% margin @ {est_gem_rate:.0f}% gem")
                k5.metric("Break-Even Gem Rate", be_gem_str, f"Max raw buy: ${econ['max_raw_buy']:.2f}")

                st.caption(
                    f"Simplified 2-outcome PSA 10 / PSA 9 model (a PSA 8 or lower reduces real EV). {FEE_SUMMARY_CAPTION}"
                )

                if st.button("➕ Add Raw-to-PSA Target to Watchlist (Hunt Raw in Tab 4)", key=f"wl_add_t1_{t1['run_id']}"):
                    replaced = add_to_watchlist({
                        "Active": True,
                        "Strategy": "Buy Raw -> PSA",
                        "Player": t1["player"],
                        "Set": t1["set_name"],
                        "Card #": t1["card_number"],
                        "Parallel Mode": t1["parallel_mode"],
                        "Specific Parallel": t1["specific_parallel"],
                        "Hunt Condition": "Raw (Ungraded)",
                        "Hunt Grade": "",
                        "Est. Exit ($)": econ["ev_gross"],
                        "Max Buy ($)": econ["max_raw_buy"],
                        "Min Profit %": target_margin_pct,
                        "Gem Rate (%)": est_gem_rate,
                        "Notes": f"{tier['name']} | PSA10 ${psa10_exit:.0f} / PSA9 ${psa9_exit:.0f} | BE {be_gem_str}",
                    })
                    st.success("Updated Watchlist entry!" if replaced else "Added to Watchlist! Open Tab 4 to hunt live raw listings.")

                with st.expander("📊 Compare All PSA Service Levels Side-by-Side"):
                    comp_rows = []
                    for t in PSA_SERVICE_LEVELS[:7]:
                        g_cost = round(t["price"] + ret_ship_card + inbound_ship, 2)
                        e_t = calc_grading_economics(
                            raw_buy_cost, g_cost, est_gem_rate, psa10_exit, psa9_exit,
                            FEE_CFG, target_margin_pct
                        )
                        b_min = add_business_days(today_dt, t["min_days"] + 8)
                        b_max = add_business_days(today_dt, t["max_days"] + 8)
                        flg = []
                        if psa10_exit > t["max_insured"]:
                            flg.append("⚠️ Upcharge")
                        if t["name"] == "Bulk" and sub_size < 15:
                            flg.append("⚠️ 15+ min")
                        be_str_t = f"{e_t['be_gem']:.1f}%" if e_t["be_gem"] is not None else ">100%"
                        comp_rows.append({
                            "PSA Tier": t["name"],
                            "Tier Fee ($)": t["price"],
                            "All-In Grade ($)": g_cost,
                            "Est. Back (+8d transit)": f"{b_min.strftime('%b %d')}–{b_max.strftime('%b %d')}",
                            "If PSA 10 ($)": e_t["profit_if_10"],
                            "If PSA 9 ($)": e_t["profit_if_9"],
                            "EV Profit ($)": e_t["ev_profit"],
                            "EV Margin (%)": e_t["ev_margin"],
                            "Max Raw Buy ($)": e_t["max_raw_buy"],
                            "Break-Even Gem": be_str_t,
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
                            "Max Raw Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
                        },
                        hide_index=True,
                        use_container_width=True,
                    )
            else:
                st.info("Enter an **Est. PSA 10 Resale ($)** above (or use the fallback button in the PSA 10 Comps tab) to calculate the grading verdict.")

    # -----------------------------------------------------------------
    # MODE B: BUY GRADED SLAB -> FLIP NOW (BUY-NOW & EXIT PRICE SOLVER)
    # -----------------------------------------------------------------
    else:
        st.caption(
            "Evaluate whether a **graded slab** is a good buy right now. Use **0-credit manual mode** by typing a known market price "
            "(from Card Ladder or eBay) below, or optionally pull **1-credit recent eBay comps** (`count=240`) to benchmark the current market automatically."
        )

        g1, g2, g3 = st.columns([1.2, 1.0, 2.2])
        with g1:
            gb_grader = st.selectbox("Grader", ["PSA", "BGS", "SGC", "CGC"], index=0, key="t1g_grader")
        with g2:
            gb_grade = st.text_input("Grade", value="10", placeholder="e.g., 10, 9, 9.5", key="t1g_grade").strip()
        with g3:
            target_slab_str = f"{gb_grader} {gb_grade}".strip()
            st.write("")
            st.write("")
            if st.button(f"Optional: Pull Recent {target_slab_str} Sold Comps (1 Credit)", key="btn_t1g_pull"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add your COMPSNIPER_API_KEY in the sidebar or Streamlit Secrets first.")
                elif not player_name.strip() or not set_name.strip():
                    st.warning("Enter both Player Name and Set Name in the top bar first (or skip comps and type Market Price manually below).")
                elif parallel_mode == "Specific Parallel" and not specific_parallel.strip():
                    st.warning("Enter a Target Parallel Keyword (or switch to Base Only).")
                else:
                    q_graded = build_scrape_query(
                        player_name, set_name, card_number, parallel_mode, specific_parallel,
                        exclude_keywords, force_grade=target_slab_str
                    )
                    try:
                        with st.spinner(f"Pulling 240 recent {target_slab_str} sales..."):
                            g_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_graded, relevance_flag="true")
                            st.session_state["last_quota"] = quota
                            g_rows, g_scanned, g_dropped, g_30d = parse_single_grade_comps(
                                g_json, target_slab_str, fallback_slab_ship,
                                parallel_mode, specific_parallel, exclude_keywords, exclude_numbered,
                                player_name, set_name, card_number
                            )
                            st.session_state["tab1_graded_data"] = {
                                "run_id": uuid.uuid4().hex[:8],
                                "query": q_graded,
                                "slab_str": target_slab_str,
                                "player": player_name.strip(),
                                "set_name": set_name.strip(),
                                "card_number": card_number.strip(),
                                "parallel_mode": parallel_mode,
                                "specific_parallel": specific_parallel.strip(),
                                "scanned": g_scanned,
                                "dropped": g_dropped,
                                "sales_30d": g_30d,
                                "rows": g_rows,
                            }
                    except Exception as e:
                        st.error(str(e))

        t1g = st.session_state.get("tab1_graded_data")
        comp_mkt_avg = 0.0
        comp_run_sig = "manual"
        if t1g:
            comp_run_sig = t1g["run_id"]
            drop_msg = f" | Auto-dropped **{t1g['dropped']}** outlier(s)" if t1g["dropped"] > 0 else ""
            st.caption(
                f"Comps for **{t1g['slab_str']}**: Scanned **{t1g['scanned']}** sales | "
                f"30-day velocity: **{t1g['sales_30d']}** sales{drop_msg} | Query: `{t1g['query']}`"
            )
            if t1g["rows"]:
                with st.expander(f"📄 Review Trimmed {t1g['slab_str']} Sold Comps ({len(t1g['rows'])})", expanded=True):
                    df_g = pd.DataFrame(t1g["rows"])[
                        ["Include", "Trim Note", "Date", "Price Source", "Title", "Sold Price ($)", "Shipping ($)", "Total ($)", "URL"]
                    ]
                    ed_g = st.data_editor(
                        df_g,
                        key=f"ed_t1g_{t1g['run_id']}_{len(t1g['rows'])}",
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
                    inc_g = ed_g[ed_g["Include"].fillna(False)]
                    if len(inc_g) > 0:
                        comp_mkt_avg = round(float(inc_g["Sold Price ($)"].mean()), 2)
            else:
                st.info(f"No clean {t1g['slab_str']} comps matched that query. Enter Current Market Price manually below.")

        st.subheader("🏷️ Buy-Now Analysis & Required Exit Price Calculator")
        gb1, gb2, gb3, gb4 = st.columns([1.3, 1.3, 1.2, 1.2])
        with gb1:
            gb_buy_price = st.number_input(
                "Your All-In Buy Price ($)",
                min_value=0.0, value=100.0, step=5.0,
                key="t1g_buy_price",
                help="Item + inbound shipping. Modeled at 0% inbound purchase tax."
            )
        with gb2:
            default_mkt_val = float(comp_mkt_avg) if comp_mkt_avg > 0 else 0.0
            gb_market_price = st.number_input(
                "Current Market Price ($)",
                min_value=0.0, value=default_mkt_val, step=5.0,
                key=f"t1g_mkt_{comp_run_sig}_{default_mkt_val}",
                help="Auto-filled from trimmed comps if pulled, or enter manually (0 credits) from Card Ladder / eBay."
            )
        with gb3:
            gb_target_pct = st.number_input(
                "Target Profit (%)",
                min_value=1.0, max_value=50.0, value=15.0, step=1.0,
                key="t1g_tgt_pct"
            )
        with gb4:
            gb_basis = st.radio(
                "Profit Basis",
                ["ROI", "Net Margin"],
                horizontal=True,
                key="t1g_basis",
                help="ROI = Net Profit / Buy Price. Net Margin = Net Profit / Exit Price."
            )

        if gb_buy_price > 0:
            be_exit = solve_required_exit_price(gb_buy_price, 0.0, FEE_CFG, profit_basis="ROI", is_raw_item=False)
            req_exit = solve_required_exit_price(gb_buy_price, gb_target_pct, FEE_CFG, profit_basis=gb_basis, is_raw_item=False)
            req_bd = calc_ebay_sale_breakdown(req_exit, FEE_CFG, is_raw_item=False) if req_exit else None
            req_profit = round(req_bd["net_proceeds"] - gb_buy_price, 2) if req_bd else None

            max_buy_today = (
                calc_max_buy_for_target(gb_market_price, gb_target_pct, FEE_CFG, profit_basis=gb_basis, is_raw_item=False)
                if gb_market_price > 0
                else 0.0
            )

            # --- Good Buy Now? Verdict ---
            if gb_market_price > 0 and req_exit is not None:
                mkt_prof, mkt_marg, mkt_net = calc_flip_metrics(gb_buy_price, gb_market_price, FEE_CFG, is_raw_item=False)
                mkt_roi = round((mkt_prof / gb_buy_price) * 100.0, 1) if mkt_prof is not None else 0.0
                disc_dollars = round(gb_market_price - gb_buy_price, 2)
                disc_pct = round((disc_dollars / gb_market_price) * 100.0, 1)
                needed_lift = round(req_exit - gb_market_price, 2)
                needed_lift_pct = round((needed_lift / gb_market_price) * 100.0, 1)

                if req_exit <= gb_market_price:
                    st.success(
                        f"✅ **GOOD BUY NOW** — Buying at **${gb_buy_price:.2f}** is **{disc_pct:.1f}% (${disc_dollars:.2f}) below market**. "
                        f"Your required **{gb_target_pct:.0f}% {gb_basis}** exit (**${req_exit:.2f}**) is already at or below current market (**${gb_market_price:.2f}**), "
                        f"yielding **${mkt_prof:+.2f}** (**{mkt_roi:+.1f}% ROI** / **{mkt_marg:+.1f}% margin**) if flipped today."
                    )
                elif needed_lift_pct <= 15.0 and mkt_prof is not None and mkt_prof > 0:
                    st.warning(
                        f"🟡 **HOLD / APPRECIATION PLAY** — Positive profit today (**${mkt_prof:+.2f}**, {mkt_roi:+.1f}% ROI), "
                        f"but needs **+${needed_lift:.2f} (+{needed_lift_pct:.1f}%)** above current market to hit **{gb_target_pct:.0f}% {gb_basis}** "
                        f"(Exit **${req_exit:.2f}**). Cross-check Tab 2's 2-2-2 Ceiling & 3–6 mo trend, or negotiate down to **${max_buy_today:.2f}**."
                    )
                elif needed_lift_pct <= 15.0:
                    st.warning(
                        f"🟡 **NEEDS APPRECIATION (LOSS IF SOLD TODAY)** — Selling at today's market nets **${mkt_prof:+.2f}**. "
                        f"You need a **+${needed_lift:.2f} (+{needed_lift_pct:.1f}%)** run-up to **${req_exit:.2f}** to hit **{gb_target_pct:.0f}% {gb_basis}**. "
                        f"Target buy for an immediate flip: **${max_buy_today:.2f}**."
                    )
                else:
                    st.error(
                        f"🛑 **PASS / OVERPAYING** — Required exit (**${req_exit:.2f}**) sits **+${needed_lift:.2f} (+{needed_lift_pct:.1f}%)** "
                        f"above current market (**${gb_market_price:.2f}**). To clear **{gb_target_pct:.0f}% {gb_basis}** at today's market, "
                        f"max all-in buy is **${max_buy_today:.2f}**."
                    )

                m1, m2, m3, m4, m5 = st.columns(5)
                buy_vs_lbl = f"{disc_pct:+.1f}% below mkt" if disc_dollars >= 0 else f"{abs(disc_pct):.1f}% above mkt"
                m1.metric("Buy vs. Market", f"${gb_buy_price:.2f}", buy_vs_lbl)
                m2.metric(
                    f"Required Exit ({gb_target_pct:.0f}% {gb_basis})",
                    f"${req_exit:.2f}",
                    f"Net +${req_profit:.2f} | Fees ${req_bd['total_fees']:.2f}"
                )
                m3.metric(
                    "If Sold @ Market Today",
                    f"${mkt_prof:+.2f}",
                    f"{mkt_roi:+.1f}% ROI | {mkt_marg:+.1f}% margin"
                )
                be_vs_mkt = round(be_exit - gb_market_price, 2) if be_exit is not None else 0.0
                be_delta_txt = f"${abs(be_vs_mkt):.2f} below mkt" if be_vs_mkt <= 0 else f"+${be_vs_mkt:.2f} above mkt"
                m4.metric("Break-Even Exit", f"${be_exit:.2f}" if be_exit else "N/A", be_delta_txt)
                m5.metric("Max Buy @ Today's Mkt", f"${max_buy_today:.2f}", f"For {gb_target_pct:.0f}% {gb_basis} now")
            else:
                if req_exit is not None and req_bd is not None:
                    st.info(
                        f"At a **${gb_buy_price:.2f}** buy price, you need to sell at **${req_exit:.2f}** to clear "
                        f"**{gb_target_pct:.0f}% {gb_basis}** (**+${req_profit:.2f}** net profit after **${req_bd['total_fees']:.2f}** est. eBay fees). "
                        f"Enter a **Current Market Price ($)** above (or pull 1-credit comps) to get a **Good Buy Now** verdict."
                    )
                    m1, m2, m3 = st.columns(3)
                    m1.metric("All-In Buy Price", f"${gb_buy_price:.2f}", "0% purchase tax")
                    m2.metric("Break-Even Exit", f"${be_exit:.2f}" if be_exit else "N/A", "0% profit")
                    m3.metric(f"Required Exit ({gb_target_pct:.0f}% {gb_basis})", f"${req_exit:.2f}", f"Net +${req_profit:.2f}")

            st.caption(FEE_SUMMARY_CAPTION)

            # --- 0% / 10% / 15% / 20% / 25% Exit Price Ladder ---
            st.markdown("#### 📊 Required Exit Price Ladder (ROI vs. Net Margin)")
            ladder_pcts = [0.0, 10.0, 15.0, 20.0, 25.0]
            if float(gb_target_pct) not in ladder_pcts:
                ladder_pcts = sorted(ladder_pcts + [float(gb_target_pct)])

            ladder_rows = []
            for pct_v in ladder_pcts:
                ex_roi = solve_required_exit_price(gb_buy_price, pct_v, FEE_CFG, profit_basis="ROI", is_raw_item=False)
                ex_mrg = solve_required_exit_price(gb_buy_price, pct_v, FEE_CFG, profit_basis="Net Margin", is_raw_item=False)
                prof_roi = round(_raw_net_proceeds(ex_roi, FEE_CFG, False) - gb_buy_price, 2) if ex_roi else None
                prof_mrg = round(_raw_net_proceeds(ex_mrg, FEE_CFG, False) - gb_buy_price, 2) if ex_mrg else None

                if gb_market_price > 0 and ex_roi is not None:
                    d_roi = round(((ex_roi - gb_market_price) / gb_market_price) * 100.0, 1)
                    vs_roi_str = f"{d_roi:+.1f}%"
                else:
                    vs_roi_str = "—"

                if gb_market_price > 0 and ex_mrg is not None:
                    d_mrg = round(((ex_mrg - gb_market_price) / gb_market_price) * 100.0, 1)
                    vs_mrg_str = f"{d_mrg:+.1f}%"
                else:
                    vs_mrg_str = "—"

                lbl_t = "Break-Even (0%)" if pct_v == 0.0 else f"{pct_v:.0f}% Target"
                ladder_rows.append({
                    "Goal": lbl_t,
                    "Exit — ROI ($)": ex_roi,
                    "Net Profit — ROI ($)": prof_roi,
                    "ROI Exit vs Mkt": vs_roi_str,
                    "Exit — Margin ($)": ex_mrg,
                    "Net Profit — Margin ($)": prof_mrg,
                    "Margin Exit vs Mkt": vs_mrg_str,
                })

            st.dataframe(
                pd.DataFrame(ladder_rows),
                column_config={
                    "Exit — ROI ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Profit — ROI ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Exit — Margin ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Net Profit — Margin ($)": st.column_config.NumberColumn(format="$%.2f"),
                },
                hide_index=True,
                use_container_width=True,
            )

            # --- 1-Click Add to Watchlist ---
            if st.button(f"➕ Add {target_slab_str} Target to Watchlist (Hunt in Tab 4)", key="wl_add_t1g"):
                wl_p = player_name.strip() or (t1g["player"] if t1g else "")
                wl_s = set_name.strip() or (t1g["set_name"] if t1g else "")
                wl_n = card_number.strip() or (t1g["card_number"] if t1g else "")
                if not wl_p:
                    st.warning("Enter a Player Name in the top bar before adding this slab to your Watchlist.")
                else:
                    exit_save = gb_market_price if gb_market_price > 0 else (req_exit or 0.0)
                    max_buy_save = max_buy_today if gb_market_price > 0 else gb_buy_price
                    replaced = add_to_watchlist({
                        "Active": True,
                        "Strategy": "Flip Slab",
                        "Player": wl_p,
                        "Set": wl_s,
                        "Card #": wl_n,
                        "Parallel Mode": parallel_mode,
                        "Specific Parallel": specific_parallel.strip(),
                        "Hunt Condition": "Graded",
                        "Hunt Grade": target_slab_str,
                        "Est. Exit ($)": exit_save,
                        "Max Buy ($)": max_buy_save,
                        "Min Profit %": float(gb_target_pct),
                        "Gem Rate (%)": 0.0,
                        "Notes": f"Buy-Now Eval | Target {gb_target_pct:.0f}% {gb_basis} | Req Exit ${req_exit:.2f}" if req_exit else "Buy-Now Eval",
                    })
                    st.success("Updated Watchlist entry!" if replaced else "Added to Watchlist! Open Tab 4 to hunt live deals.")
        else:
            st.info("Enter **Your All-In Buy Price ($)** above to calculate required exit prices and your Good Buy Now verdict.")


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
                        "player": player_name.strip(),
                        "set_name": set_name.strip(),
                        "card_number": card_number.strip(),
                        "parallel_mode": parallel_mode,
                        "specific_parallel": specific_parallel.strip(),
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
        is_raw_t2 = (t2["grader"] == "raw")
        label_grade = "Raw" if is_raw_t2 else f"{t2['grader']} {t2['grade']}".strip()

        if t2["matched_name"]:
            st.info(f"**Matched Alt Card:** {t2['matched_name']} — **{label_grade}** ({len(df_all)} total sales loaded)")
        else:
            st.caption(f"Loaded **{len(df_all)}** multi-year sales for `{t2['keyword']}` ({label_grade}).")

        if df_all.empty:
            st.warning("No dated sales returned. Try shortening the Alt Keyword or use the optional Alt Card Catalog search above.")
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

            prof_now, marg_now, _ = calc_flip_metrics(cur_price, ceiling_val, FEE_CFG, is_raw_item=is_raw_t2)
            prof_flr, marg_flr, _ = calc_flip_metrics(floor_val, ceiling_val, FEE_CFG, is_raw_item=is_raw_t2)
            max_buy_for_ceil = calc_max_buy_for_target(ceiling_val, target_margin_pct, FEE_CFG, profit_basis="Net Margin", is_raw_item=is_raw_t2)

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
            st.caption(FEE_SUMMARY_CAPTION)

            if st.button("➕ Add Flip Target to Watchlist (Hunt in Tab 4)", key=f"wl_add_t2_{t2['run_id']}"):
                wl_player = t2["player"] or t2["matched_name"] or t2["keyword"]
                replaced = add_to_watchlist({
                    "Active": True,
                    "Strategy": "Flip Raw" if is_raw_t2 else "Flip Slab",
                    "Player": wl_player,
                    "Set": t2["set_name"],
                    "Card #": t2["card_number"],
                    "Parallel Mode": t2["parallel_mode"],
                    "Specific Parallel": t2["specific_parallel"],
                    "Hunt Condition": "Raw (Ungraded)" if is_raw_t2 else "Graded",
                    "Hunt Grade": "" if is_raw_t2 else label_grade,
                    "Est. Exit ($)": ceiling_val,
                    "Max Buy ($)": max_buy_for_ceil,
                    "Min Profit %": 10.0,
                    "Gem Rate (%)": 0.0,
                    "Notes": f"2-2-2 Channel: Floor ${floor_val:.0f} / Ceiling ${ceiling_val:.0f}",
                })
                st.success("Updated Watchlist entry!" if replaced else "Added to Watchlist! Open Tab 4 to hunt live deals.")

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


# =====================================================================
# TAB 3: LIQUIDITY-FIRST GRADING DISCOVERY (INVERTED FUNNEL)
# =====================================================================
with tab3:
    st.caption(
        "Screen **Liquidity + Spread + Break-Even Gem Rate first** using fast 240-sale calls (no timeouts), "
        "then verify Gem Rate at **0 credits on GemRate** only for the winners that clear your math."
    )

    disc_t1, disc_t2, disc_t3 = st.tabs([
        "1️⃣ Release / Player Liquidity Screener (1 Credit)",
        "2️⃣ Shortlist Batch Spread & Break-Even Screener",
        "3️⃣ Free High-Bid Auction Radar (0 Credits)"
    ])

    # --- Tool 3A: Release / Player PSA 10 Liquidity Screener (1 Credit, count=240) ---
    with disc_t1:
        st.caption(
            "Scans **240 recent PSA 10 sales** for a single release (e.g., `2020 Prizm Football` or `2024 Topps Chrome`) "
            "or a single player (e.g., `Jayden Daniels`), filters out parallels and low-dollar commons, and groups repeat sales to show real liquidity."
        )

        r1, r2, r3 = st.columns([2.2, 1.4, 1.4])
        with r1:
            rel_query = st.text_input("Release / Set OR Player Name", placeholder="e.g., 2020 Prizm Football or Jayden Daniels", key="t3_rel_q")
        with r2:
            rel_scope = st.selectbox("Grouping Mode", ["Single Release / Set", "Single Player (Multi-Set)"], index=0, key="t3_rel_scope")
        with r3:
            rel_pmode = st.selectbox("Parallel Filter", ["Base Only", "Specific Parallel", "All Parallels"], index=0, key="t3_rel_pm")

        rel_spec_par = ""
        if rel_pmode == "Specific Parallel":
            rel_spec_par = st.text_input("Target Parallel", placeholder="e.g., Silver, Refractor", key="t3_rel_sp")

        r4, r5, r6, r7 = st.columns([1, 1, 1, 1.5])
        with r4:
            rel_min_p = st.number_input("Min PSA 10 Price ($)", min_value=10.0, value=65.0, step=10.0, key="t3_rel_minp",
                                        help="Filters out low-dollar slabs that cannot clear PSA Bulk + fees.")
        with r5:
            rel_max_p = st.number_input("Max PSA 10 Price ($)", min_value=50.0, value=500.0, step=50.0, key="t3_rel_maxp",
                                        help="$500 matches PSA Bulk / Value max insured value.")
        with r6:
            rel_min_sales = st.number_input("Min Repeat Sales", min_value=1, max_value=20, value=2, step=1, key="t3_rel_mins")
        with r7:
            st.write("")
            st.write("")
            if st.button("Scan 240 Recent PSA 10 Sales (1 Credit)", type="primary", key="btn_t3_rel_scan"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY in the sidebar first.")
                elif not rel_query.strip():
                    st.warning("Enter a Release/Set or Player Name first.")
                else:
                    excl_str = DEFAULT_BASE_EXCLUDES if rel_pmode == "Base Only" else (
                        "auto, autograph, printing plate" if rel_pmode == "Specific Parallel" else ""
                    )
                    q_rel = build_scrape_query(
                        player="" if rel_scope.startswith("Single Release") else rel_query,
                        card_set=rel_query if rel_scope.startswith("Single Release") else "",
                        card_num="",
                        mode=rel_pmode,
                        specific_parallel=rel_spec_par,
                        exclude_csv=excl_str,
                        force_grade="PSA 10",
                    )
                    try:
                        with st.spinner("Scanning 240 recent PSA 10 sales & grouping by card..."):
                            rel_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_rel, relevance_flag="false")
                            st.session_state["last_quota"] = quota
                            df_rel, scanned_n, kept_n = parse_release_liquidity_240(
                                rel_json, rel_scope, rel_query.strip(), rel_pmode, rel_spec_par.strip(),
                                excl_str, rel_pmode in ("Base Only", "Specific Parallel"),
                                rel_min_p, rel_max_p, int(rel_min_sales), FEE_CFG
                            )
                            st.session_state["tab3_rel_data"] = {
                                "run_id": uuid.uuid4().hex[:8],
                                "query": q_rel,
                                "pmode": rel_pmode,
                                "spec_par": rel_spec_par.strip(),
                                "scanned": scanned_n,
                                "kept": kept_n,
                                "df": df_rel,
                            }
                    except Exception as e:
                        st.error(str(e))

        t3_rel = st.session_state.get("tab3_rel_data")
        if t3_rel:
            df_rel = t3_rel["df"]
            st.caption(
                f"Scanned **{t3_rel['scanned']}** sales → **{t3_rel['kept']}** clean PSA 10 sales in price range → "
                f"**{len(df_rel)}** liquid card group(s) | Query: `{t3_rel['query']}`"
            )
            if not df_rel.empty:
                ed_rel = st.data_editor(
                    df_rel,
                    key=f"ed_t3_rel_{t3_rel['run_id']}",
                    column_config={
                        "Pick": st.column_config.CheckboxColumn("Pick?", default=False),
                        "Median PSA 10 ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Low ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "High ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Est. PSA 10 Net ($)": st.column_config.NumberColumn(format="$%.2f"),
                    },
                    disabled=["Card #", "PSA 10 Sales", "30d Sales", "Median PSA 10 ($)", "Low ($)", "High ($)", "Est. PSA 10 Net ($)", "Latest", "Sample Title"],
                    hide_index=True,
                    use_container_width=True,
                )
                st.caption("Tip: You can edit the auto-extracted **Player** or **Set** cells right in the table before sending checked rows to the Batch Shortlist.")

                picked_rel = ed_rel[ed_rel["Pick"].fillna(False)]
                rb1, rb2 = st.columns(2)
                with rb1:
                    if st.button(f"➕ Send {len(picked_rel)} Checked Card(s) to Batch Shortlist (Tool 2)", key=f"btn_rel_to_sl_{t3_rel['run_id']}"):
                        if picked_rel.empty:
                            st.warning("Check at least one row in the Pick? column first.")
                        else:
                            added_c = 0
                            for _, pr in picked_rel.iterrows():
                                if add_to_shortlist({
                                    "Player": pr["Player"],
                                    "Set": pr["Set"],
                                    "Card #": pr["Card #"],
                                    "Parallel Mode": t3_rel["pmode"],
                                    "Specific Parallel": t3_rel["spec_par"],
                                    "Est. Gem Rate (%)": 40.0,
                                }):
                                    added_c += 1
                            st.success(f"Added {added_c} card(s) to the Batch Shortlist! Switch to sub-tab 2️⃣ to score spreads & break-even gem rates.")
                with rb2:
                    if st.button("↗️ Send First Checked Card to Top Bar (Then Run Tab 1)", key=f"btn_rel_to_t1_{t3_rel['run_id']}"):
                        if picked_rel.empty:
                            st.warning("Check a row in the Pick? column first.")
                        else:
                            first_r = picked_rel.iloc[0]
                            queue_top_card(
                                player=first_r["Player"],
                                card_set=first_r["Set"],
                                card_num=first_r["Card #"],
                                p_mode=t3_rel["pmode"],
                                spec_par=t3_rel["spec_par"],
                            )
                            st.rerun()
            else:
                st.info("No grouped PSA 10 cards matched your price range and minimum repeat sales. Try lowering Min Repeat Sales to 1 or widening the price range.")

    # --- Tool 3B: Shortlist Batch Spread & Break-Even Gem Rate Screener ---
    with disc_t2:
        st.caption(
            "Batch-evaluates each card in your shortlist (**1 CompSniper credit per card**, `count=240`) and ranks by "
            "**Break-Even Gem Rate**, **PSA 9 downside recovery**, **30-day PSA 10 velocity**, and **EV Profit**."
        )

        sl_b1, sl_b2 = st.columns([1.8, 3])
        with sl_b1:
            if st.button("➕ Load Sample Shortlist (3 Cards)", key="btn_t3_sample_sl"):
                for samp in [
                    {"Player": "Joe Burrow", "Set": "2020 Prizm", "Card #": "307", "Parallel Mode": "Base Only", "Specific Parallel": "", "Est. Gem Rate (%)": 45.0},
                    {"Player": "Justin Herbert", "Set": "2020 Prizm", "Card #": "325", "Parallel Mode": "Base Only", "Specific Parallel": "", "Est. Gem Rate (%)": 45.0},
                    {"Player": "Aaron Judge", "Set": "2021 Topps", "Card #": "99", "Parallel Mode": "Base Only", "Specific Parallel": "", "Est. Gem Rate (%)": 45.0},
                ]:
                    add_to_shortlist(samp)
                st.rerun()
        with sl_b2:
            st.caption("Add cards directly below (click the bottom empty row) or send them from sub-tab 1️⃣.")

        sl_df_curr = normalize_shortlist_df(pd.DataFrame(st.session_state.get("tab3_shortlist") or []))
        ed_sl = st.data_editor(
            sl_df_curr,
            key="t3_shortlist_editor",
            num_rows="dynamic",
            column_config={
                "Parallel Mode": st.column_config.SelectboxColumn("Parallel Mode", options=["Base Only", "Specific Parallel", "All Parallels"], default="Base Only"),
                "Est. Gem Rate (%)": st.column_config.NumberColumn(min_value=1.0, max_value=100.0, step=1.0, format="%.1f%%"),
            },
            hide_index=True,
            use_container_width=True,
        )
        valid_sl_rows = [
            r for r in normalize_shortlist_df(ed_sl).to_dict(orient="records")
            if str(r.get("Player", "")).strip() and str(r.get("Set", "")).strip()
        ]
        st.session_state["tab3_shortlist"] = normalize_shortlist_df(ed_sl).to_dict(orient="records")

        bs1, bs2, bs3, bs4 = st.columns([1.5, 1, 1, 1.8])
        with bs1:
            batch_tier_name = st.selectbox("PSA Tier", ["Bulk", "Value", "Standard", "Priority"], index=0, key="t3_btier")
        with bs2:
            batch_sub_sz = st.number_input("Cards in Sub", min_value=1, max_value=100, value=15, step=1, key="t3_bsub")
        with bs3:
            batch_in_ship = st.number_input("Inbound Ship ($)", min_value=0.0, value=1.50, step=0.50, key="t3_binsh")
        with bs4:
            st.write("")
            st.write("")
            if st.button(f"⚡ Batch-Score {len(valid_sl_rows)} Card(s) ({len(valid_sl_rows)} Credits)", type="primary", key="btn_t3_batch_run"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                elif not valid_sl_rows:
                    st.warning("Add at least one card with Player and Set to the shortlist above.")
                else:
                    tier_b = PSA_TIER_MAP[batch_tier_name]
                    scored = []
                    prog = st.progress(0.0, text="Scoring shortlist...")
                    for step_i, crow in enumerate(valid_sl_rows):
                        p_nm = str(crow["Player"]).strip()
                        s_nm = str(crow["Set"]).strip()
                        c_nm = str(crow["Card #"]).strip().lstrip("#")
                        pm_nm = str(crow["Parallel Mode"]).strip() or "Base Only"
                        sp_nm = str(crow["Specific Parallel"]).strip()
                        g_est = float(crow["Est. Gem Rate (%)"] or 40.0)
                        excl_b = DEFAULT_BASE_EXCLUDES if pm_nm == "Base Only" else (
                            "auto, autograph, printing plate" if pm_nm == "Specific Parallel" else ""
                        )
                        q_b = build_scrape_query(p_nm, s_nm, c_nm, pm_nm, sp_nm, excl_b)
                        gr_q = build_default_psa_query(s_nm, p_nm, c_nm, sp_nm)
                        try:
                            r_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_b, relevance_flag="false")
                            st.session_state["last_quota"] = quota
                            b_map, _, _, p10_vel = parse_scrape_buckets(
                                r_json, fallback_raw_ship, fallback_slab_ship,
                                pm_nm, sp_nm, excl_b, pm_nm in ("Base Only", "Specific Parallel"),
                                p_nm, s_nm, c_nm
                            )
                            raw_vals = [x["Total ($)"] for x in b_map["RAW"] if x.get("Include", True)]
                            p10_vals = [x["Sold Price ($)"] for x in b_map["PSA 10"] if x.get("Include", True)]
                            p9_vals = [x["Sold Price ($)"] for x in b_map["PSA 9"] if x.get("Include", True)]

                            raw_c = round(sum(raw_vals) / len(raw_vals), 2) if raw_vals else 0.0
                            p10_c = round(sum(p10_vals) / len(p10_vals), 2) if p10_vals else 0.0
                            p9_c = round(sum(p9_vals) / len(p9_vals), 2) if p9_vals else 0.0

                            r_ship_c, _ = calc_psa_return_ship_per_card(batch_sub_sz, p10_c)
                            grade_allin = round(tier_b["price"] + r_ship_c + batch_in_ship, 2)
                            ev_d = calc_grading_economics(
                                raw_c, grade_allin, g_est, p10_c, p9_c, FEE_CFG, target_margin_pct
                            )
                            be_val = ev_d["be_gem"]
                            verdict = (
                                "✅ GO" if (ev_d["ev_profit"] > 0 and ev_d["ev_margin"] >= target_margin_pct and p10_c > 0)
                                else ("🟡 BORDERLINE" if (ev_d["ev_profit"] > 0 and p10_c > 0) else "🛑 PASS")
                            )
                            scored.append({
                                "Verdict": verdict,
                                "Player": p_nm,
                                "Set": s_nm,
                                "Card #": c_nm,
                                "Parallel Mode": pm_nm,
                                "Specific Parallel": sp_nm,
                                "Raw Avg ($)": raw_c,
                                "PSA 10 ($)": p10_c,
                                "PSA 9 ($)": p9_c,
                                "PSA 9 Recov (%)": ev_d["psa9_recovery_pct"],
                                "BE Gem (%)": be_val if be_val is not None else 999.0,
                                "Est. Gem (%)": g_est,
                                "EV Profit ($)": ev_d["ev_profit"],
                                "EV Margin (%)": ev_d["ev_margin"],
                                "Max Raw Buy ($)": ev_d["max_raw_buy"],
                                "PSA10 30d Sales": p10_vel,
                                "GemRate Query": gr_q,
                            })
                        except Exception as e:
                            scored.append({
                                "Verdict": f"Err: {str(e)[:35]}",
                                "Player": p_nm, "Set": s_nm, "Card #": c_nm,
                                "Parallel Mode": pm_nm, "Specific Parallel": sp_nm,
                                "Raw Avg ($)": 0.0, "PSA 10 ($)": 0.0, "PSA 9 ($)": 0.0,
                                "PSA 9 Recov (%)": 0.0, "BE Gem (%)": 999.0, "Est. Gem (%)": g_est,
                                "EV Profit ($)": 0.0, "EV Margin (%)": 0.0, "Max Raw Buy ($)": 0.0,
                                "PSA10 30d Sales": 0, "GemRate Query": gr_q,
                            })
                        prog.progress((step_i + 1) / len(valid_sl_rows), text=f"Scored {step_i + 1}/{len(valid_sl_rows)}: {p_nm}")
                    prog.empty()
                    st.session_state["tab3_batch_scores"] = scored

        if st.session_state.get("tab3_batch_scores"):
            st.markdown("#### 🎯 Ranked Grading Candidates (Lowest Break-Even Gem Rate & Strongest EV)")
            sort_choice = st.radio("Sort Results By:", ["Lowest Break-Even Gem Rate", "Highest EV Profit ($)", "Highest 30d PSA 10 Sales"], horizontal=True, key="t3_bsort")
            df_bs = pd.DataFrame(st.session_state["tab3_batch_scores"])
            if sort_choice.startswith("Lowest"):
                df_bs = df_bs.sort_values(by=["BE Gem (%)", "EV Profit ($)"], ascending=[True, False])
            elif sort_choice.startswith("Highest EV"):
                df_bs = df_bs.sort_values(by="EV Profit ($)", ascending=False)
            else:
                df_bs = df_bs.sort_values(by=["PSA10 30d Sales", "EV Profit ($)"], ascending=[False, False])

            df_bs_disp = df_bs.copy()
            df_bs_disp["BE Gem (%)"] = df_bs_disp["BE Gem (%)"].apply(lambda x: None if x >= 999.0 else x)

            st.dataframe(
                df_bs_disp.drop(columns=["Parallel Mode", "Specific Parallel"]),
                column_config={
                    "Raw Avg ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "PSA 10 ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "PSA 9 ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "PSA 9 Recov (%)": st.column_config.NumberColumn(format="%.0f%%"),
                    "BE Gem (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Est. Gem (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "EV Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "EV Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Max Raw Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
                },
                hide_index=True,
                use_container_width=True,
            )

            bw1, bw2 = st.columns([2, 1.5])
            with bw1:
                go_rows = df_bs[df_bs["EV Profit ($)"] > 0]
                if not go_rows.empty:
                    if st.button(f"➕ Add All {len(go_rows)} Positive-EV Target(s) to Watchlist (Hunt Raw in Tab 4)", key="btn_t3_add_go"):
                        for _, gr_row in go_rows.iterrows():
                            be_note = f"{gr_row['BE Gem (%)']:.1f}%" if gr_row["BE Gem (%)"] < 999.0 else ">100%"
                            add_to_watchlist({
                                "Active": True,
                                "Strategy": "Buy Raw -> PSA",
                                "Player": gr_row["Player"],
                                "Set": gr_row["Set"],
                                "Card #": gr_row["Card #"],
                                "Parallel Mode": gr_row["Parallel Mode"],
                                "Specific Parallel": gr_row["Specific Parallel"],
                                "Hunt Condition": "Raw (Ungraded)",
                                "Hunt Grade": "",
                                "Est. Exit ($)": gr_row["PSA 10 ($)"],
                                "Max Buy ($)": gr_row["Max Raw Buy ($)"],
                                "Min Profit %": target_margin_pct,
                                "Gem Rate (%)": gr_row["Est. Gem (%)"],
                                "Notes": f"Batch | PSA10 ${gr_row['PSA 10 ($)']:.0f} / PSA9 ${gr_row['PSA 9 ($)']:.0f} | BE {be_note}",
                            })
                        st.success(f"Saved {len(go_rows)} positive-EV target(s) to your Watchlist!")
            with bw2:
                st.link_button(
                    "🔎 Verify Winner Gem Rates on GemRate (0 Credits)",
                    "https://www.gemrate.com/universal-search",
                    use_container_width=True,
                )

    # --- Tool 3C: Free eBay High-Bid Auction Liquidity Radar (0 CompSniper Credits) ---
    with disc_t3:
        st.caption(
            "Scans up to **100 live eBay auctions** using your free eBay Browse API keys (**0 CompSniper credits**) and filters to cards "
            "drawing heavy bidding activity—ideal for spotting hot cards before spending a credit on sold comps."
        )
        rd1, rd2, rd3, rd4, rd5 = st.columns([2.2, 1, 1, 1, 1.4])
        with rd1:
            radar_kw = st.text_input("Auction Radar Keyword", placeholder="e.g., 2020 Prizm PSA 10 or 2024 Topps Chrome", key="t3_rad_kw")
        with rd2:
            radar_min_bids = st.number_input("Min Bids", min_value=1, max_value=50, value=5, step=1, key="t3_rad_bids")
        with rd3:
            radar_min_price = st.number_input("Min Bid ($)", min_value=1.0, value=25.0, step=5.0, key="t3_rad_price")
        with rd4:
            radar_base_only = st.checkbox("Base Only", value=True, key="t3_rad_base")
        with rd5:
            st.write("")
            st.write("")
            if st.button("Scan Live High-Bid Auctions (Free)", type="primary", key="btn_t3_radar"):
                if not EBAY_APP_ID or not EBAY_CERT_ID:
                    st.error("Add your eBay App ID and Cert ID in the sidebar first.")
                elif not radar_kw.strip():
                    st.warning("Enter an Auction Radar Keyword first.")
                else:
                    try:
                        with st.spinner("Scanning live eBay auctions (0 CompSniper credits)..."):
                            token = get_ebay_oauth_token(EBAY_APP_ID, EBAY_CERT_ID)
                            q_rad = build_scrape_query(
                                player="", card_set=radar_kw, card_num="",
                                mode="Base Only" if radar_base_only else "All Parallels",
                                specific_parallel="",
                                exclude_csv=DEFAULT_BASE_EXCLUDES if radar_base_only else "",
                            )
                            rad_resp = search_browse_api(token, q_rad, filter_str="buyingOptions:{AUCTION}", sort="endingSoonest", limit=100)
                            rad_rows = []
                            for it in rad_resp.get("itemSummaries", []):
                                title = it.get("title", "")
                                if radar_base_only and not matches_card_identity(
                                    title, "Base Only", "", DEFAULT_BASE_EXCLUDES, True,
                                    player="", card_set=radar_kw, card_num=""
                                ):
                                    continue
                                bids = int(it.get("bidCount", 0) or 0)
                                bp, bsh, btot = parse_live_total_cost(it, fallback_slab_ship)
                                if bids < radar_min_bids or bp < radar_min_price:
                                    continue
                                hrs_l, t_l, et_s, off_pk = parse_auction_timing(it.get("itemEndDate", ""))
                                rad_rows.append({
                                    "Bids": bids,
                                    "Current + Ship ($)": btot,
                                    "Current Bid ($)": bp,
                                    "Time Left": t_l,
                                    "Off-Peak?": "🌙 Yes" if off_pk else "",
                                    "Ends (ET)": et_s,
                                    "Card #": extract_card_num_from_title(title),
                                    "Title": title,
                                    "URL": it.get("itemWebUrl", ""),
                                })
                            st.session_state["tab3_radar_data"] = {
                                "query": q_rad,
                                "scanned": len(rad_resp.get("itemSummaries", [])),
                                "rows": rad_rows,
                            }
                    except Exception as e:
                        st.error(str(e))

        t3_rad = st.session_state.get("tab3_radar_data")
        if t3_rad:
            st.caption(f"Scanned **{t3_rad['scanned']}** live auctions → **{len(t3_rad['rows'])}** active high-bid listing(s) | Query: `{t3_rad['query']}`")
            if t3_rad["rows"]:
                df_rad = pd.DataFrame(t3_rad["rows"]).sort_values(by=["Bids", "Current + Ship ($)"], ascending=[False, False])
                st.dataframe(
                    df_rad,
                    column_config={
                        "Current + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Current Bid ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "URL": st.column_config.LinkColumn("eBay", display_text="View"),
                    },
                    hide_index=True,
                    use_container_width=True,
                )
            else:
                st.info("No active auctions met your Min Bids and Min Bid ($) filters. Try lowering Min Bids or broadening the keyword.")

    # --- Optional Collapsed Expander: Small / Vintage Set PSA Pop Lookup (120s timeout) ---
    st.divider()
    with st.expander("🏛️ Optional: Small / Vintage Set PSA Pop Lookup (/v1/psa/set, 120s Timeout)", expanded=False):
        st.caption(
            "Best suited for vintage releases or smaller insert sets. Massive modern parallel sets (Prizm/Select/Chrome) "
            "contain tens of thousands of PSA specs and can still exceed API timeouts."
        )
        vs1, vs2, vs3 = st.columns([2.2, 1, 1.5])
        with vs1:
            v_set_kw = st.text_input("PSA Set Keyword", placeholder="e.g., 1986 Fleer Basketball", key="t3_v_kw")
        with vs2:
            v_set_yr = st.text_input("Year (Opt)", placeholder="e.g., 1986", key="t3_v_yr")
        with vs3:
            st.write("")
            st.write("")
            if st.button("Find PSA Sets (1 Credit)", key="btn_t3_v_sets"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                elif not v_set_kw.strip():
                    st.warning("Enter a PSA Set Keyword.")
                else:
                    try:
                        with st.spinner("Searching /v1/psa/sets..."):
                            rs, quota = fetch_psa_sets_cached(COMPSNIPER_API_KEY, v_set_kw, v_set_yr)
                            st.session_state["last_quota"] = quota
                            st.session_state["tab3_psa_sets"] = rs
                    except Exception as e:
                        st.error(str(e))

        v_hid = ""
        v_nm = ""
        if st.session_state.get("tab3_psa_sets") is not None:
            v_opts = parse_psa_sets_list(st.session_state["tab3_psa_sets"])
            if v_opts:
                v_map = {lbl: (hid, nm) for hid, lbl, nm in v_opts}
                v_pick = st.selectbox("Select Set:", list(v_map.keys()), key="t3_v_pick")
                v_hid, v_nm = v_map[v_pick]

        vh1, vh2 = st.columns([2, 1.5])
        with vh1:
            v_manual_hid = st.text_input("headingId", value=v_hid, key=f"t3_vhid_{v_hid}").strip()
        with vh2:
            st.write("")
            st.write("")
            if st.button("Pull Set Pop (1 Credit, 120s Timeout)", key="btn_t3_v_pull"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                elif not v_manual_hid:
                    st.warning("Enter or select a headingId first.")
                else:
                    try:
                        with st.spinner("Fetching /v1/psa/set (up to 120s)..."):
                            rj, quota = fetch_psa_set_cached(COMPSNIPER_API_KEY, v_manual_hid)
                            st.session_state["last_quota"] = quota
                            st.session_state["tab3_psa_set_raw"] = {"heading_id": v_manual_hid, "set_name_hint": v_nm or v_set_kw, "raw": rj}
                    except Exception as e:
                        st.error(str(e))

        if st.session_state.get("tab3_psa_set_raw"):
            vs_obj = st.session_state["tab3_psa_set_raw"]
            df_vs, vs_title, vs_tot = parse_psa_set_cards(vs_obj["raw"], set_name_hint=vs_obj["set_name_hint"], base_only=True, min_pop=100, min_gem_pct=30.0)
            st.caption(f"Set: **{vs_title}** ({len(df_vs)} cards >= 100 pop & >= 30% gem rate out of {vs_tot} total).")
            if not df_vs.empty:
                st.dataframe(df_vs.head(50), hide_index=True, use_container_width=True)


# =====================================================================
# TAB 4: LIVE BIN & AUCTION FLIP HUNTER (FREE EBAY BROWSE API)
# =====================================================================
with tab4:
    st.caption(
        "Hunts live **Buy It Now**, **Stale Best Offer**, and **24-Hour Auction** deals across your saved Watchlist using the **free eBay Browse API** "
        "(**0 CompSniper credits**), enforcing your **≥ 10% net profit** floor after all eBay Store, Promoted, shipping/handling, and buyer-tax fee-basis costs."
    )

    with st.expander(f"📋 Manage Watchlist ({len(st.session_state.get('watchlist') or [])} Cards) — Edit, Add, or Delete Rows", expanded=True):
        wl_b1, wl_b2 = st.columns([1.6, 3])
        with wl_b1:
            if st.button("➕ Load Sample Watchlist (Test Tab 4)", key="btn_load_sample_wl"):
                sample_rows = [
                    {
                        "Active": True, "Strategy": "Flip Slab", "Player": "Joe Burrow",
                        "Set": "2020 Prizm", "Card #": "307", "Parallel Mode": "Base Only",
                        "Specific Parallel": "", "Hunt Condition": "Graded", "Hunt Grade": "PSA 10",
                        "Est. Exit ($)": 220.0,
                        "Max Buy ($)": calc_max_buy_for_target(220.0, 10.0, FEE_CFG, profit_basis="Net Margin", is_raw_item=False),
                        "Min Profit %": 10.0, "Gem Rate (%)": 0.0, "Notes": "Sample graded flip",
                        "Updated": date.today().strftime("%Y-%m-%d"),
                    },
                    {
                        "Active": True, "Strategy": "Buy Raw -> PSA", "Player": "Aaron Judge",
                        "Set": "2021 Topps", "Card #": "99", "Parallel Mode": "Base Only",
                        "Specific Parallel": "", "Hunt Condition": "Raw (Ungraded)", "Hunt Grade": "",
                        "Est. Exit ($)": 45.0, "Max Buy ($)": 5.0,
                        "Min Profit %": 15.0, "Gem Rate (%)": 50.0, "Notes": "Sample raw bulk target",
                        "Updated": date.today().strftime("%Y-%m-%d"),
                    },
                ]
                for sr_item in sample_rows:
                    add_to_watchlist(sr_item)
                st.rerun()
        with wl_b2:
            st.caption("Use **⬆️ Save Sheet** in the sidebar to sync this Watchlist to Google Sheets for automatic background scans.")

        wl_df_curr = normalize_watchlist_df(pd.DataFrame(st.session_state.get("watchlist") or []))
        edited_wl = st.data_editor(
            wl_df_curr,
            key="main_wl_editor",
            num_rows="dynamic",
            column_config={
                "Active": st.column_config.CheckboxColumn("Hunt?", default=True),
                "Strategy": st.column_config.SelectboxColumn("Strategy", options=["Flip Slab", "Buy Raw -> PSA", "Flip Raw"], default="Flip Slab"),
                "Parallel Mode": st.column_config.SelectboxColumn("Parallel Mode", options=["Base Only", "Specific Parallel", "All Parallels"], default="Base Only"),
                "Hunt Condition": st.column_config.SelectboxColumn("Condition", options=["Graded", "Raw (Ungraded)"], default="Graded"),
                "Est. Exit ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Max Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Min Profit %": st.column_config.NumberColumn(format="%.1f%%"),
                "Gem Rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
            },
            hide_index=True,
            use_container_width=True,
        )
        st.session_state["watchlist"] = normalize_watchlist_df(edited_wl).to_dict(orient="records")

    st.subheader("⚙️ Live Deal Hunter Rules")
    hc1, hc2, hc3, hc4 = st.columns(4)
    with hc1:
        hunt_min_profit_pct = st.slider("Min Net Profit Floor (%)", min_value=5, max_value=35, value=10, step=1, key="t4_min_prof")
    with hc2:
        hunt_profit_basis = st.radio(
            "10% Floor Basis", ["Net Margin", "ROI"], horizontal=True, key="t4_basis",
            help="Net Margin = Profit / Exit Price. ROI = Profit / Buy Cost."
        )
    with hc3:
        recalc_flip_max = st.checkbox(
            "Auto-calc Flip Max Buy from Exit & Live Fees",
            value=True, key="t4_recalc",
            help="Automatically applies your sidebar eBay Store, 2% Promoted, $7 label + $2 handling & 7.5% buyer tax to Flip rows. Raw->PSA rows always use their saved Max Buy."
        )
    with hc4:
        bo_headroom_pct = st.slider("Best Offer Range Above Max Buy (%)", min_value=5, max_value=40, value=25, step=5, key="t4_bo_pct")

    hc5, hc6, hc7, hc8 = st.columns(4)
    with hc5:
        stale_days_cut = st.number_input("Stale BO Threshold (Days)", min_value=7, max_value=180, value=30, step=5, key="t4_stale")
    with hc6:
        casual_fb_cut = st.number_input("Casual Seller Max Feedback", min_value=10, max_value=1000, value=100, step=25, key="t4_fb")
    with hc7:
        low_bid_cut = st.number_input("Low-Bid Flag (<= Bids)", min_value=0, max_value=20, value=5, step=1, key="t4_bids")
    with hc8:
        auc_hours_window = st.number_input("Auction Window (Hours)", min_value=1, max_value=72, value=24, step=1, key="t4_hrs")

    st.caption(FEE_SUMMARY_CAPTION)

    active_wl_rows = [
        r for r in (st.session_state.get("watchlist") or [])
        if r.get("Active") and str(r.get("Player", "")).strip()
    ]

    if st.button(f"🚀 Hunt Live Deals Across {len(active_wl_rows)} Active Watchlist Card(s) (0 CompSniper Credits)", type="primary", key="btn_t4_hunt"):
        if not EBAY_APP_ID or not EBAY_CERT_ID:
            st.error("Add your eBay App ID and Cert ID in the sidebar (or Streamlit Secrets) to run the free live hunter.")
        elif not active_wl_rows:
            st.warning("Add at least one Active card to your Watchlist above (or click Load Sample Watchlist).")
        else:
            try:
                token = get_ebay_oauth_token(EBAY_APP_ID, EBAY_CERT_ID)
                bin_deals = []
                auc_deals = []
                scan_errors = []
                now_utc = datetime.now(timezone.utc)
                end_window = (now_utc + timedelta(hours=int(auc_hours_window))).strftime("%Y-%m-%dT%H:%M:%SZ")

                prog = st.progress(0.0, text="Hunting live eBay listings...")
                for idx_w, w in enumerate(active_wl_rows):
                    w_player = str(w.get("Player", "")).strip()
                    w_set = str(w.get("Set", "")).strip()
                    w_num = str(w.get("Card #", "")).strip()
                    w_pmode = str(w.get("Parallel Mode", "Base Only")).strip() or "Base Only"
                    w_spec = str(w.get("Specific Parallel", "")).strip()
                    w_cond = str(w.get("Hunt Condition", "Graded")).strip() or "Graded"
                    w_grade = str(w.get("Hunt Grade", "")).strip()
                    w_strat = str(w.get("Strategy", "Flip Slab")).strip()
                    w_exit = clean_float(w.get("Est. Exit ($)"), 0.0) or 0.0
                    w_saved_max = clean_float(w.get("Max Buy ($)"), 0.0) or 0.0
                    is_raw_hunt = (w_cond == "Raw (Ungraded)")
                    fb_ship = fallback_raw_ship if is_raw_hunt else fallback_slab_ship

                    if w_strat == "Buy Raw -> PSA" or not recalc_flip_max or w_exit <= 0:
                        eff_max_buy = w_saved_max
                    else:
                        eff_max_buy = calc_max_buy_for_target(
                            w_exit, float(hunt_min_profit_pct), FEE_CFG,
                            profit_basis=hunt_profit_basis, is_raw_item=is_raw_hunt
                        )

                    num_lbl = f"#{w_num}" if w_num else ""
                    grade_lbl_card = "Raw" if is_raw_hunt else w_grade
                    card_label = " ".join(p for p in [w_set, w_player, num_lbl, w_spec, grade_lbl_card] if p)
                    w_excl = DEFAULT_BASE_EXCLUDES if w_pmode == "Base Only" else (
                        "auto, autograph, printing plate" if w_pmode == "Specific Parallel" else ""
                    )
                    q_live = build_scrape_query(
                        w_player, w_set, w_num, w_pmode, w_spec, w_excl,
                        force_grade="RAW_ONLY" if is_raw_hunt else w_grade
                    )

                    try:
                        bin_resp = search_browse_api(token, q_live, filter_str="buyingOptions:{FIXED_PRICE}", sort="newlyListed", limit=60)
                        for it in bin_resp.get("itemSummaries", []):
                            title = it.get("title", "")
                            if not matches_card_identity(
                                title, w_pmode, w_spec, w_excl,
                                w_pmode in ("Base Only", "Specific Parallel"),
                                player=w_player, card_set=w_set, card_num=w_num
                            ):
                                continue
                            if not matches_grade_condition(title, w_cond, w_grade):
                                continue

                            ask_p, ask_ship, ask_tot = parse_live_total_cost(it, fb_ship)
                            if ask_tot <= 0 or eff_max_buy <= 0:
                                continue

                            b_opts = it.get("buyingOptions", [])
                            has_bo = "BEST_OFFER" in b_opts
                            age_d = days_since_listed(it.get("itemCreationDate"))
                            fb_score = it.get("seller", {}).get("feedbackScore", 9999)
                            is_stale = has_bo and (age_d is not None and age_d >= stale_days_cut)
                            is_casual = fb_score <= casual_fb_cut

                            is_instant = ask_tot <= eff_max_buy
                            bo_ceiling = eff_max_buy * (1.0 + (bo_headroom_pct / 100.0))
                            is_bo_target = (not is_instant) and has_bo and (ask_tot <= bo_ceiling)

                            if not (is_instant or is_bo_target):
                                continue

                            if w_strat == "Buy Raw -> PSA":
                                est_prof = round(eff_max_buy - ask_tot, 2)
                                est_pct = None
                            else:
                                est_prof, est_marg, _ = calc_flip_metrics(ask_tot, w_exit, FEE_CFG, is_raw_item=is_raw_hunt)
                                est_pct = round((est_prof / ask_tot) * 100.0, 1) if (hunt_profit_basis == "ROI" and est_prof is not None and ask_tot > 0) else est_marg

                            flags = ["🟢 INSTANT BUY"] if is_instant else ["🟡 SEND OFFER"]
                            if is_stale:
                                flags.append(f"📉 Stale ({age_d}d)")
                            if is_casual:
                                flags.append(f"👤 Casual ({fb_score} FB)")

                            target_offer = max(1.0, round(eff_max_buy - ask_ship, 2))
                            bin_deals.append({
                                "Priority": 0 if is_instant else (1 if is_stale else 2),
                                "Action": " | ".join(flags),
                                "Watchlist Card": card_label,
                                "Strategy": w_strat,
                                "Buy + Ship ($)": ask_tot,
                                "Max Buy ($)": round(eff_max_buy, 2),
                                "Target Offer ($)": target_offer if not is_instant else ask_p,
                                "Est. Exit ($)": round(w_exit, 2),
                                "Est. Net Profit ($)": est_prof,
                                f"Est. {hunt_profit_basis} (%)": est_pct,
                                "Days": age_d if age_d is not None else "N/A",
                                "Seller FB": fb_score,
                                "Title": title,
                                "URL": it.get("itemWebUrl", ""),
                            })

                        auc_resp = search_browse_api(
                            token, q_live,
                            filter_str=f"buyingOptions:{{AUCTION}},itemEndDate:[..{end_window}]",
                            sort="endingSoonest", limit=50
                        )
                        for it in auc_resp.get("itemSummaries", []):
                            title = it.get("title", "")
                            if not matches_card_identity(
                                title, w_pmode, w_spec, w_excl,
                                w_pmode in ("Base Only", "Specific Parallel"),
                                player=w_player, card_set=w_set, card_num=w_num
                            ):
                                continue
                            if not matches_grade_condition(title, w_cond, w_grade):
                                continue

                            hrs_left, t_left, et_str, off_peak = parse_auction_timing(it.get("itemEndDate", ""))
                            if hrs_left is None or hrs_left < 0 or hrs_left > auc_hours_window:
                                continue

                            bid_p, bid_ship, bid_tot = parse_live_total_cost(it, fb_ship)
                            if eff_max_buy <= 0 or bid_tot > eff_max_buy:
                                continue

                            bids = it.get("bidCount", 0)
                            headroom = round(eff_max_buy - bid_tot, 2)
                            max_snipe_bid = max(0.0, round(eff_max_buy - bid_ship, 2))

                            if w_strat == "Buy Raw -> PSA":
                                est_prof = headroom
                                est_pct = None
                            else:
                                est_prof, est_marg, _ = calc_flip_metrics(bid_tot, w_exit, FEE_CFG, is_raw_item=is_raw_hunt)
                                est_pct = round((est_prof / bid_tot) * 100.0, 1) if (hunt_profit_basis == "ROI" and est_prof is not None and bid_tot > 0) else est_marg

                            a_flags = []
                            if off_peak:
                                a_flags.append("🌙 Off-Peak")
                            if bids <= low_bid_cut:
                                a_flags.append("👀 Low Bids")
                            if not a_flags:
                                a_flags.append("⏳ Snipeable")

                            auc_deals.append({
                                "HoursSort": hrs_left,
                                "Signals": " | ".join(a_flags),
                                "Time Left": t_left,
                                "Watchlist Card": card_label,
                                "Strategy": w_strat,
                                "Current + Ship ($)": bid_tot,
                                "Max Snipe Bid ($)": max_snipe_bid,
                                "Headroom ($)": headroom,
                                "Est. Exit ($)": round(w_exit, 2),
                                "Profit @ Cur Bid ($)": est_prof,
                                f"{hunt_profit_basis} @ Bid (%)": est_pct,
                                "Bids": bids,
                                "Ends (ET)": et_str,
                                "Title": title,
                                "URL": it.get("itemWebUrl", ""),
                            })
                    except Exception as card_err:
                        scan_errors.append(f"{card_label}: {card_err}")

                    prog.progress((idx_w + 1) / len(active_wl_rows), text=f"Scanned {idx_w + 1}/{len(active_wl_rows)}: {card_label}")
                prog.empty()

                st.session_state["tab4_results"] = {
                    "ran_at": datetime.now(EASTERN_TZ).strftime("%I:%M %p ET"),
                    "basis": hunt_profit_basis,
                    "min_pct": hunt_min_profit_pct,
                    "bin_deals": bin_deals,
                    "auc_deals": auc_deals,
                    "errors": scan_errors,
                }
            except Exception as e:
                st.error(f"Live Hunt Error: {e}")

    t4 = st.session_state.get("tab4_results")
    if t4:
        st.caption(
            f"Last live sweep: **{t4['ran_at']}** | Profit floor: **≥ {t4['min_pct']}% {t4['basis']}** | "
            f"Found **{len(t4['bin_deals'])}** BIN/Offer deal(s) & **{len(t4['auc_deals'])}** snipeable auction(s)."
        )
        for err_msg in t4.get("errors") or []:
            st.warning(err_msg)

        basis_lbl = t4["basis"]
        pct_bin_col = f"Est. {basis_lbl} (%)"
        pct_auc_col = f"{basis_lbl} @ Bid (%)"

        st.markdown("#### 🟢 Buy It Now & Best Offer Opportunities")
        if t4["bin_deals"]:
            df_bin = pd.DataFrame(t4["bin_deals"]).sort_values(by=["Priority", "Est. Net Profit ($)"], ascending=[True, False]).drop(columns=["Priority"])
            st.dataframe(
                df_bin,
                column_config={
                    "Buy + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Max Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Target Offer ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Exit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Net Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    pct_bin_col: st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay", display_text="Open"),
                },
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info("No active BIN or negotiable Best Offer listings currently meet your profit floor.")

        st.markdown("#### ⏳ Snipeable 24-Hour Auctions (Current Bid + Ship <= Max Buy)")
        if t4["auc_deals"]:
            df_auc = pd.DataFrame(t4["auc_deals"]).sort_values(by="HoursSort", ascending=True).drop(columns=["HoursSort"])
            st.dataframe(
                df_auc,
                column_config={
                    "Current + Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Max Snipe Bid ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Headroom ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Est. Exit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Profit @ Cur Bid ($)": st.column_config.NumberColumn(format="$%.2f"),
                    pct_auc_col: st.column_config.NumberColumn(format="%.1f%%"),
                    "URL": st.column_config.LinkColumn("eBay", display_text="Bid"),
                },
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info("No auctions ending within your window currently sit below your Max Buy ceiling.")


# =====================================================================
# TAB 5: AUTOMATED AUCTION SNIPER REVIEW QUEUE (GOOGLE SHEETS BACKED)
# =====================================================================
with tab5:
    st.caption(
        "Your **5-minute daily sanity check**. Background GitHub Actions scans feed vetted deals here automatically. "
        "Verify the card photo & parsed parallel, mark winners **APPROVED**, and send them to **Myibidder** or **Gixen**."
    )

    t5_top1, t5_top2, t5_top3, t5_top4 = st.columns([1.4, 1.2, 1.2, 1.6])
    with t5_top1:
        if st.button("🔄 Refresh Queue from Google Sheet", type="primary", use_container_width=True, key="btn_t5_refresh"):
            st.session_state.pop("t5_queue_df", None)
            st.session_state["t5_refresh_ver"] = st.session_state.get("t5_refresh_ver", 0) + 1
    with t5_top2:
        t5_lane_filter = st.selectbox("Lane", ["All", "Watchlist", "Discovery"], index=0, key="t5_lane_flt")
    with t5_top3:
        t5_status_filter = st.multiselect(
            "Status", ["NEW", "APPROVED", "EXPORTED", "SKIPPED"],
            default=["NEW", "APPROVED"], key="t5_stat_flt"
        )
    with t5_top4:
        t5_hide_ended = st.checkbox("Hide Ended Auctions", value=True, key="t5_hide_ended")

    try:
        sniper_db = get_sniper_db()
    except Exception as db_err:
        sniper_db = None
        st.error(f"Google Sheets connection error: {db_err}")

    if sniper_db is None:
        st.info(
            "Connect your **Grassi Cards Sniper DB** Google Sheet by adding `GSHEET_ID` and "
            "`GOOGLE_SERVICE_ACCOUNT_JSON` to Streamlit Cloud → **Settings → Secrets**."
        )
    else:
        if "t5_queue_df" not in st.session_state:
            with st.spinner("Loading Sniper Queue from Google Sheet..."):
                st.session_state["t5_queue_df"] = sniper_db.load_queue_df()

        q_df = st.session_state["t5_queue_df"].copy()

        if q_df.empty:
            st.info("No deals queued yet. Trigger a manual run in **GitHub → Actions → Grassi Cards Auto-Sniper Scan** to populate your first batch.")
        else:
            # Refresh live Time Left & ended status on display
            now_utc_t5 = datetime.now(timezone.utc)
            live_time_left = []
            is_ended_flags = []
            for end_s in q_df["Ends (UTC)"].astype(str):
                dt_end = parse_iso_date(end_s)
                if not dt_end:
                    live_time_left.append("N/A")
                    is_ended_flags.append(False)
                else:
                    sec_left = (dt_end - now_utc_t5).total_seconds()
                    if sec_left <= 0:
                        live_time_left.append("Ended")
                        is_ended_flags.append(True)
                    else:
                        h_l, m_l = divmod(int(sec_left // 60), 60)
                        live_time_left.append(f"{h_l}h {m_l}m" if h_l > 0 else f"{m_l}m")
                        is_ended_flags.append(False)

            q_df["Time Left"] = live_time_left
            q_df["_ended"] = is_ended_flags
            q_df["_row_idx"] = q_df.index

            for num_c in ("Confidence", "Est. Exit ($)", "Current Bid ($)", "Inbound Ship ($)", "Max Bid ($)", "Headroom ($)", "Est. Profit ($)", "Fee ($)"):
                q_df[num_c] = pd.to_numeric(q_df[num_c], errors="coerce").fillna(0.0)

            view_mask = q_df["Status"].isin(t5_status_filter)
            if t5_lane_filter != "All":
                view_mask &= (q_df["Lane"] == t5_lane_filter)
            if t5_hide_ended:
                view_mask &= (~q_df["_ended"])

            view_df = q_df[view_mask].copy()

            # --- Daily Capital Guardrail Banner ---
            g1, g2, g3, g4 = st.columns([1.2, 1.2, 1.2, 1.4])
            with g1:
                daily_budget_cap = st.number_input("Daily Cash Budget ($)", min_value=50.0, value=300.0, step=50.0, key="t5_budget")
            with g2:
                est_win_rate = st.slider("Est. Auction Win Rate (%)", min_value=5, max_value=60, value=20, step=5, key="t5_winrate")

            st.caption(f"Showing **{len(view_df)}** of **{len(q_df)}** total queued auctions. Change **Status** to `APPROVED` or `SKIPPED`, then click **Save Decisions**.")

            display_cols = [
                "_row_idx", "Status", "Image URL", "Lane", "Time Left", "Parsed Card",
                "Title", "Confidence", "Comp Source", "Comp Count",
                "Est. Exit ($)", "Current Bid ($)", "Inbound Ship ($)",
                "Max Bid ($)", "Est. Profit ($)", "Bids", "Item ID", "URL"
            ]
            editor_key = (
                f"t5_queue_editor_{st.session_state.get('t5_refresh_ver', 0)}_"
                f"{t5_lane_filter}_{'-'.join(sorted(t5_status_filter))}_{t5_hide_ended}"
            )
            edited_t5 = st.data_editor(
                view_df[display_cols],
                key=editor_key,
                column_config={
                    "_row_idx": None,
                    "Status": st.column_config.SelectboxColumn(
                        "Status", options=["NEW", "APPROVED", "SKIPPED", "EXPORTED"], required=True
                    ),
                    "Image URL": st.column_config.ImageColumn("Photo", width="small"),
                    "Confidence": st.column_config.NumberColumn("Conf", format="%.2f"),
                    "Est. Exit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Current Bid ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Inbound Ship ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "Max Bid ($)": st.column_config.NumberColumn("Max Bid ($)", format="$%.2f"),
                    "Est. Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                    "URL": st.column_config.LinkColumn("eBay", display_text="Open"),
                },
                disabled=[
                    "Image URL", "Lane", "Time Left", "Parsed Card", "Title", "Confidence",
                    "Comp Source", "Comp Count", "Est. Exit ($)", "Current Bid ($)",
                    "Inbound Ship ($)", "Est. Profit ($)", "Bids", "Item ID", "URL"
                ],
                hide_index=True,
                use_container_width=True,
            )

            approved_now = edited_t5[edited_t5["Status"] == "APPROVED"]
            total_approved_bids = float(approved_now["Max Bid ($)"].sum())
            est_cash_outlay = round(total_approved_bids * (est_win_rate / 100.0), 2)

            g3.metric("Approved Max-Bid Total", f"${total_approved_bids:,.2f}", f"{len(approved_now)} snipe(s)")
            g4.metric(
                f"Est. Spend (@ {est_win_rate}% win)",
                f"${est_cash_outlay:,.2f}",
                "⚠️ Over Daily Cap" if est_cash_outlay > daily_budget_cap else "✅ Within Daily Cap",
                delta_color="inverse" if est_cash_outlay > daily_budget_cap else "normal",
            )

            act1, act2 = st.columns([1.6, 2.4])
            with act1:
                if st.button("💾 Save Status & Max Bid Edits to Google Sheet", type="primary", use_container_width=True, key="btn_t5_save"):
                    full_df = st.session_state["t5_queue_df"].copy()
                    full_df["Max Bid ($)"] = pd.to_numeric(full_df["Max Bid ($)"], errors="coerce").fillna(0.0)
                    for _, erow in edited_t5.iterrows():
                        r_idx = int(erow["_row_idx"])
                        full_df.at[r_idx, "Status"] = erow["Status"]
                        full_df.at[r_idx, "Max Bid ($)"] = round(float(erow["Max Bid ($)"]), 2)
                    sniper_db.save_queue_df(full_df)
                    st.session_state["t5_queue_df"] = full_df
                    st.success("Saved decisions to Google Sheet!")
            with act2:
                st.caption("Tip: You can tweak any **Max Bid ($)** right inside the table before saving and exporting.")

            # --- Sniper Handoff: Myibidder Quick-Copy + Gixen CSV ---
            if not approved_now.empty:
                st.divider()
                st.subheader(f"🎯 Ready to Snipe ({len(approved_now)} Approved Auction(s))")

                snipe_offset = st.number_input("Snipe Offset (seconds before end)", min_value=3, max_value=15, value=6, step=1, key="t5_offset")

                ho1, ho2 = st.columns(2)
                with ho1:
                    st.markdown("#### 🎯 Myibidder Web Quick-Copy ($0)")
                    st.link_button("Open Myibidder Web Dashboard", "https://www.myibidder.com/", use_container_width=True)
                    for _, arow in approved_now.iterrows():
                        item_id_s = str(arow["Item ID"]).strip()
                        max_b_s = f"{float(arow['Max Bid ($)']):.2f}"
                        st.markdown(f"**{arow['Parsed Card']}** — Ends in `{arow['Time Left']}`")
                        mc1, mc2 = st.columns(2)
                        with mc1:
                            st.code(item_id_s, language=None)
                        with mc2:
                            st.code(max_b_s, language=None)

                with ho2:
                    st.markdown("#### ⚡ Gixen Mirror Bulk CSV (Ready Anytime)")
                    gixen_df = pd.DataFrame([
                        {
                            "item_id": str(r["Item ID"]).strip(),
                            "max_bid": f"{float(r['Max Bid ($)']):.2f}",
                            "snipe_offset": int(snipe_offset),
                            "comment": f"Exit ${float(r['Est. Exit ($)']):.0f} | {str(r['Parsed Card'])[:40]}",
                        }
                        for _, r in approved_now.iterrows()
                    ])
                    st.download_button(
                        f"⬇️ Download Gixen CSV ({len(gixen_df)} Snipes)",
                        data=gixen_df.to_csv(index=False).encode("utf-8"),
                        file_name=f"grassi_snipes_{date.today().strftime('%Y%m%d')}.csv",
                        mime="text/csv",
                        use_container_width=True,
                    )
                    if st.button("✅ Mark Approved Rows as EXPORTED", use_container_width=True, key="btn_t5_mark_exp"):
                        full_df = st.session_state["t5_queue_df"].copy()
                        for _, erow in approved_now.iterrows():
                            full_df.at[int(erow["_row_idx"]), "Status"] = "EXPORTED"
                        sniper_db.save_queue_df(full_df)
                        st.session_state["t5_queue_df"] = full_df
                        st.session_state["t5_refresh_ver"] = st.session_state.get("t5_refresh_ver", 0) + 1
                        st.success("Marked as EXPORTED in Google Sheet!")
                        st.rerun()
