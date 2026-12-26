import streamlit as st
import pandas as pd
import requests
import base64
import re
import uuid
import calendar
from datetime import datetime, date, timezone, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

# --- Page Config ---
st.set_page_config(page_title="Grassi Cards: 4-Tab Deal & Discovery Suite", layout="wide")
st.title("📈 Grassi Cards: Deal Evaluator, Discovery & Flip Hunter")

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


# --- Initialize Session State ---
for state_key in (
    "tab1_data", "tab1_gem_data", "tab2_alt_data", "tab2_alt_search",
    "tab3_psa_sets", "tab3_psa_set_raw", "tab3_batch_scores", "tab3_alt_recent",
    "tab4_results", "last_quota"
):
    if state_key not in st.session_state:
        st.session_state[state_key] = None

if "watchlist" not in st.session_state:
    st.session_state["watchlist"] = []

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
    """Ensures uploaded or edited Watchlist DataFrames conform to WATCHLIST_COLUMNS."""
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


def add_to_watchlist(row_dict):
    """Adds or updates a Watchlist entry (deduping by Player + Set + Card # + Hunt Grade + Strategy)."""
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


def calc_flip_metrics(buy_cost, exit_price, fee_cfg, is_raw_item=False):
    if exit_price is None or exit_price <= 0:
        return None, None, 0.0
    bd = calc_ebay_sale_breakdown(exit_price, fee_cfg, is_raw_item=is_raw_item)
    net_proceeds = bd["net_proceeds"]
    net_profit = net_proceeds - buy_cost
    net_margin = (net_profit / exit_price) * 100.0
    return round(net_profit, 2), round(net_margin, 1), round(net_proceeds, 2)


def calc_max_buy_for_target(exit_price, target_pct, fee_cfg, profit_basis="Net Margin", is_raw_item=False):
    """Returns max all-in buy cost to hit target_pct as either Net Margin (% of exit) or ROI (% of buy cost)."""
    if exit_price is None or exit_price <= 0:
        return 0.0
    _, _, net_proceeds = calc_flip_metrics(0.0, exit_price, fee_cfg, is_raw_item=is_raw_item)
    if profit_basis == "ROI":
        return max(0.0, round(net_proceeds / (1.0 + (target_pct / 100.0)), 2))
    return max(0.0, round(net_proceeds - (exit_price * (target_pct / 100.0)), 2))


def calc_grading_economics(raw_buy, all_in_grade_cost, gem_rate_pct, psa10_exit, psa9_exit, fee_cfg, target_margin_pct):
    """Computes 2-outcome PSA 10 / PSA 9 EV economics, Break-Even Gem Rate, and Max Raw Buy."""
    total_cost = raw_buy + all_in_grade_cost
    _, _, net10 = calc_flip_metrics(0.0, psa10_exit, fee_cfg, is_raw_item=False)
    _, _, net9 = calc_flip_metrics(0.0, psa9_exit, fee_cfg, is_raw_item=False)

    profit_if_10 = round(net10 - total_cost, 2)
    profit_if_9 = round(net9 - total_cost, 2)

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
    """Enforces Raw vs. exact target slab grade for Tab 4 live eBay hunting."""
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
    """Removes severe price outliers against the full bucket median before slicing the latest 10."""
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


@st.cache_data(ttl=86400)
def fetch_psa_sets_cached(api_key, keyword, year=""):
    params = {"keyword": keyword.strip()}
    if year and str(year).strip():
        params["year"] = str(year).strip()
    return compsniper_get(api_key, "/v1/psa/sets", params, timeout=25)


@st.cache_data(ttl=86400)
def fetch_psa_set_cached(api_key, heading_id):
    return compsniper_get(api_key, "/v1/psa/set", {"headingId": str(heading_id).strip()}, timeout=50)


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


@st.cache_data(ttl=3600)
def fetch_alt_recent_sales_cached(api_key, category="football", count=250, grader="", grade=""):
    params = {"category": category.strip().lower(), "count": str(int(count)), "page": "1"}
    if grader and grader != "All":
        params["grader"] = grader
    if grade and grade.strip():
        params["grade"] = grade.strip()
    return compsniper_get(api_key, "/v1/alt/recent-sales", params, timeout=45)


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
    """Parses /v1/psa/sets into selectable (headingId, label, set_name) tuples."""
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


def parse_psa_set_cards(raw_set, set_name_hint="", base_only=True, min_pop=200, min_gem_pct=45.0, player_filter=""):
    """Parses /v1/psa/set population rows and filters for liquid, high-gem grading targets."""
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

        if player_filter and player_filter.lower() not in full_desc.lower():
            continue

        if base_only:
            if variety and variety.lower() not in ("base", "none"):
                continue
            if re.search(r"(?:/|\bout of\s*)\d+", full_desc, re.IGNORECASE):
                continue
            if any(re.search(rf"\b{re.escape(w)}\b", full_desc, re.IGNORECASE) for w in active_excludes):
                continue

        # Extract pop counts defensively across common /v1/psa/set layouts
        grades = c.get("grades") or c.get("population") or {}
        pop_10 = clean_float(first_not_none(c.get("psa10"), c.get("grade10"), c.get("pop10")))
        pop_9 = clean_float(first_not_none(c.get("psa9"), c.get("grade9"), c.get("pop9")))
        total_pop = clean_float(first_not_none(c.get("total"), c.get("totalGraded"), c.get("totalPop")))

        if isinstance(grades, dict):
            if pop_10 is None:
                pop_10 = clean_float(first_not_none(grades.get("10"), grades.get("psa10"), grades.get("PSA 10"), grades.get("grade10")))
            if pop_9 is None:
                pop_9 = clean_float(first_not_none(grades.get("9"), grades.get("psa9"), grades.get("PSA 9"), grades.get("grade9")))
            if total_pop is None:
                total_pop = clean_float(first_not_none(grades.get("total"), grades.get("totalGraded")))
        elif isinstance(grades, list):
            for entry in grades:
                if not isinstance(entry, dict):
                    continue
                g_lbl = str(entry.get("grade", "")).lower().replace("psa", "").strip()
                cnt = clean_float(first_not_none(entry.get("count"), entry.get("pop"), entry.get("population")))
                if g_lbl == "10" and pop_10 is None:
                    pop_10 = cnt
                elif g_lbl == "9" and pop_9 is None:
                    pop_9 = cnt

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
            "Variety": variety or "Base",
            "Total Pop": int(total_pop),
            "PSA 10 Pop": int(pop_10) if pop_10 is not None else 0,
            "PSA 9 Pop": int(pop_9) if pop_9 is not None else 0,
            "Gem Rate (%)": round(gem_rate, 1),
            "Spec ID": str(first_not_none(c.get("specId"), c.get("id"), "")),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by=["Total Pop", "Gem Rate (%)"], ascending=[False, False]).reset_index(drop=True)
    return df, set_title, len(cards)


def parse_alt_recent_sales(raw_recent):
    """Groups /v1/alt/recent-sales rows by card + grade to rank the most liquid cards right now."""
    payload = raw_recent.get("data", raw_recent) if isinstance(raw_recent, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    items = payload.get("items") or payload.get("sales") or payload.get("results") or []
    rows = []
    if isinstance(items, list):
        for s in items:
            if not isinstance(s, dict):
                continue
            price = clean_float(first_not_none(s.get("price"), s.get("priceUsd"), s.get("soldPrice"), s.get("amount")))
            if price is None or price <= 0:
                continue
            card_obj = s.get("card") or s.get("asset") or {}
            name = str(first_not_none(
                s.get("name"), s.get("title"), s.get("cardName"), s.get("description"),
                card_obj.get("name") if isinstance(card_obj, dict) else None,
                card_obj.get("title") if isinstance(card_obj, dict) else None,
                ""
            )).strip()
            if not name:
                continue
            grader = str(first_not_none(s.get("grader"), s.get("gradingCompany"), "RAW")).upper()
            grade = str(first_not_none(s.get("grade"), "")).strip()
            grade_lbl = f"{grader} {grade}".strip() if grader != "RAW" else "RAW"
            dt = parse_iso_date(first_not_none(s.get("soldDate"), s.get("date"), s.get("saleDate"), s.get("endedAt")))
            rows.append({
                "Card": name,
                "Grade": grade_lbl,
                "Price ($)": round(price, 2),
                "Date": dt.date() if dt else date.today(),
                "Venue": str(first_not_none(s.get("venue"), s.get("marketplace"), "Alt")).upper(),
            })

    if not rows:
        return pd.DataFrame(), pd.DataFrame()
    df_raw = pd.DataFrame(rows)
    grouped = (
        df_raw.groupby(["Card", "Grade"], as_index=False)
        .agg(
            Sales=("Price ($)", "count"),
            Median=("Price ($)", "median"),
            Low=("Price ($)", "min"),
            High=("Price ($)", "max"),
            Latest=("Date", "max"),
        )
        .rename(columns={"Median": "Median ($)", "Low": "Low ($)", "High": "High ($)"})
        .sort_values(by=["Sales", "Median ($)"], ascending=[False, False])
        .reset_index(drop=True)
    )
    grouped["Median ($)"] = grouped["Median ($)"].round(2)
    return grouped, df_raw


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
# --- Sidebar: Credentials, Store Fees, Shipping & Watchlist CSV ---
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
    st.header("🔑 eBay Browse API (Tab 4 — Free)")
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
    st.header("📋 Watchlist CSV Sync")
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
# --- Main 4-Tab Suite ---
# =====================================================================
tab1, tab2, tab3, tab4 = st.tabs([
    "💎 Tab 1: Raw-to-PSA Grading Check",
    "📈 Tab 2: 2-Year Channel & 3–6 Mo Outlook",
    "🔭 Tab 3: Grading Discovery Scanner",
    "🎯 Tab 4: Live BIN & Auction Flip Hunter (Free)"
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
            k3.metric("If PSA 9 (Net)", f"${econ['profit_if_9']:+.2f}", f"Net proceeds ${econ['net9']:.2f}")
            k4.metric("Expected Value (EV)", f"${econ['ev_profit']:+.2f}", f"{econ['ev_margin']:+.1f}% margin @ {est_gem_rate:.0f}% gem")
            k5.metric("Break-Even Gem Rate", be_gem_str, f"Max raw buy: ${econ['max_raw_buy']:.2f}")

            st.caption(
                f"Simplified 2-outcome PSA 10 / PSA 9 model (a PSA 8 or lower reduces real EV). {FEE_SUMMARY_CAPTION}"
            )

            # 1-Click Add to Watchlist (for hunting Raw copies in Tab 4)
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
                        "Max Raw Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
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

            # 1-Click Add to Watchlist (for hunting in Tab 4)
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
# TAB 3: LIQUID RAW-TO-PSA GRADING DISCOVERY SCANNER
# =====================================================================
with tab3:
    st.caption(
        "Discover high-pop, high-gem, fast-moving grading targets across an entire release (**1 credit per set**, cached 24h) "
        "or scan an entire sport's recent sales leaderboard (**1 credit**), then batch-price your top candidates."
    )

    disc_sub1, disc_sub2 = st.tabs([
        "🏆 Set-Wide PSA Gem Rate & Pop Filter (/v1/psa/set)",
        "⚡ Sport-Wide Liquidity Leaderboard (/v1/alt/recent-sales)"
    ])

    # --- Sub-Tab 3A: Set-Wide PSA Gem Rate Scanner ---
    with disc_sub1:
        ds1, ds2, ds3 = st.columns([2.5, 1, 1.5])
        with ds1:
            set_search_kw = st.text_input("Search PSA Set Name", placeholder="e.g., Panini Prizm Football or Topps Chrome", key="t3_set_kw")
        with ds2:
            set_search_yr = st.text_input("Year (Opt)", placeholder="e.g., 2020", key="t3_set_yr")
        with ds3:
            st.write("")
            st.write("")
            if st.button("1. Find PSA Sets (1 Credit)", key="btn_t3_sets"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                elif not set_search_kw.strip():
                    st.warning("Enter a PSA set keyword first.")
                else:
                    try:
                        with st.spinner("Searching /v1/psa/sets..."):
                            res_sets, quota = fetch_psa_sets_cached(COMPSNIPER_API_KEY, set_search_kw, set_search_yr)
                            st.session_state["last_quota"] = quota
                            st.session_state["tab3_psa_sets"] = res_sets
                    except Exception as e:
                        st.error(str(e))

        picked_hid = ""
        picked_set_name = ""
        if st.session_state.get("tab3_psa_sets") is not None:
            set_opts = parse_psa_sets_list(st.session_state["tab3_psa_sets"])
            if set_opts:
                opt_map = {lbl: (hid, nm) for hid, lbl, nm in set_opts}
                chosen_set_lbl = st.selectbox("Select PSA Set:", list(opt_map.keys()), key="t3_set_pick")
                picked_hid, picked_set_name = opt_map[chosen_set_lbl]
            else:
                st.warning("No matching PSA sets found. Try a broader set keyword.")
                with st.expander("🔧 Raw /v1/psa/sets JSON (Debug)"):
                    st.json(st.session_state["tab3_psa_sets"])

        hid_col1, hid_col2 = st.columns([2, 1.5])
        with hid_col1:
            manual_hid = st.text_input(
                "PSA Set headingId (auto-filled above or paste from psacard.com/pop URL)",
                value=picked_hid,
                placeholder="e.g., 186265",
                key=f"t3_hid_{picked_hid}"
            ).strip()
        with hid_col2:
            st.write("")
            st.write("")
            if st.button("2. Scan Entire Set Pop & Gem Rates (1 Credit / 24h)", type="primary", key="btn_t3_load_set"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                elif not manual_hid:
                    st.warning("Select a set above or enter a PSA headingId.")
                else:
                    try:
                        with st.spinner("Fetching /v1/psa/set (large sets take ~10–20s; cached 24h)..."):
                            raw_set_json, quota = fetch_psa_set_cached(COMPSNIPER_API_KEY, manual_hid)
                            st.session_state["last_quota"] = quota
                            st.session_state["tab3_psa_set_raw"] = {
                                "heading_id": manual_hid,
                                "set_name_hint": picked_set_name or set_search_kw.strip(),
                                "raw": raw_set_json,
                            }
                            st.session_state["tab3_batch_scores"] = None
                    except Exception as e:
                        st.error(str(e))

        t3_set = st.session_state.get("tab3_psa_set_raw")
        if t3_set:
            f1, f2, f3, f4 = st.columns([1, 1, 1, 1.5])
            with f1:
                min_pop_f = st.number_input("Min Total Graded Pop", min_value=10, max_value=50000, value=250, step=50, key="t3_min_pop")
            with f2:
                min_gem_f = st.slider("Min Gem Rate (%)", min_value=10, max_value=90, value=45, step=5, key="t3_min_gem")
            with f3:
                base_only_f = st.checkbox("Base Cards Only", value=True, key="t3_base_only")
            with f4:
                player_sub_f = st.text_input("Filter Player (Opt)", placeholder="e.g., Burrow", key="t3_pfilt").strip()

            df_set_filtered, resolved_set_name, total_set_cards = parse_psa_set_cards(
                t3_set["raw"],
                set_name_hint=t3_set["set_name_hint"],
                base_only=base_only_f,
                min_pop=min_pop_f,
                min_gem_pct=float(min_gem_f),
                player_filter=player_sub_f,
            )

            st.caption(
                f"Set: **{resolved_set_name or t3_set['heading_id']}** | "
                f"**{len(df_set_filtered)}** candidate(s) passed filters out of **{total_set_cards}** total checklist entries."
            )

            if not df_set_filtered.empty:
                st.dataframe(
                    df_set_filtered.head(100),
                    column_config={
                        "Total Pop": st.column_config.NumberColumn(format="%d"),
                        "PSA 10 Pop": st.column_config.NumberColumn(format="%d"),
                        "PSA 9 Pop": st.column_config.NumberColumn(format="%d"),
                        "Gem Rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    },
                    hide_index=True,
                    use_container_width=True,
                )

                # Action Row: Send 1 card to Tab 1 OR Batch-Price Top N
                act1, act2 = st.columns([2, 2])
                with act1:
                    cand_opts = [
                        f"#{r['Card #']} {r['Card / Player']} (Pop {r['Total Pop']:,} | Gem {r['Gem Rate (%)']:.1f}%)"
                        for _, r in df_set_filtered.head(40).iterrows()
                    ]
                    picked_cand_idx = st.selectbox(
                        "Pick a Discovery Candidate to Evaluate:",
                        range(len(cand_opts)),
                        format_func=lambda i: cand_opts[i],
                        key="t3_cand_pick"
                    )
                    if st.button("↗️ Send Candidate to Top Bar (Then Run Tab 1)", key="btn_t3_send"):
                        row_sel = df_set_filtered.iloc[picked_cand_idx]
                        queue_top_card(
                            player=row_sel["Card / Player"],
                            card_set=resolved_set_name,
                            card_num=row_sel["Card #"],
                            p_mode="Base Only" if base_only_f else "All Parallels",
                        )
                        st.rerun()

                with act2:
                    batch_n = st.number_input("Batch-Price Top N Candidates (1 Credit Each)", min_value=1, max_value=10, value=5, step=1, key="t3_batch_n")
                    batch_tier_name = st.selectbox("PSA Tier for Batch Scoring", ["Bulk", "Value", "Standard"], index=0, key="t3_batch_tier")
                    if st.button(f"⚡ Batch-Score Spread & EV on Top {int(batch_n)} ({int(batch_n)} Credits)", key="btn_t3_batch"):
                        if not COMPSNIPER_API_KEY:
                            st.error("Add COMPSNIPER_API_KEY first.")
                        else:
                            tier_b = PSA_TIER_MAP[batch_tier_name]
                            scored = []
                            prog = st.progress(0.0, text="Scoring candidates...")
                            top_slice = df_set_filtered.head(int(batch_n))
                            for step_i, (_, crow) in enumerate(top_slice.iterrows()):
                                p_nm = str(crow["Card / Player"]).strip()
                                c_nm = str(crow["Card #"]).strip()
                                q_b = build_scrape_query(
                                    p_nm, resolved_set_name, c_nm,
                                    "Base Only" if base_only_f else "All Parallels",
                                    "", DEFAULT_BASE_EXCLUDES if base_only_f else ""
                                )
                                try:
                                    r_json, quota = fetch_scrape_240_cached(COMPSNIPER_API_KEY, q_b, relevance_flag="false")
                                    st.session_state["last_quota"] = quota
                                    b_map, _, _, p10_vel = parse_scrape_buckets(
                                        r_json, fallback_raw_ship, fallback_slab_ship,
                                        "Base Only" if base_only_f else "All Parallels",
                                        "", DEFAULT_BASE_EXCLUDES if base_only_f else "",
                                        base_only_f, p_nm, resolved_set_name, c_nm
                                    )
                                    def _mean_col(b_rows, col):
                                        kept_r = [x[col] for x in b_rows if x.get("Include", True)]
                                        return round(sum(kept_r) / len(kept_r), 2) if kept_r else 0.0

                                    raw_c = _mean_col(b_map["RAW"], "Total ($)")
                                    p10_c = _mean_col(b_map["PSA 10"], "Sold Price ($)")
                                    p9_c = _mean_col(b_map["PSA 9"], "Sold Price ($)")

                                    r_ship_c, _ = calc_psa_return_ship_per_card(15 if batch_tier_name == "Bulk" else 5, p10_c)
                                    grade_allin = round(tier_b["price"] + r_ship_c + 1.50, 2)
                                    ev_d = calc_grading_economics(
                                        raw_c, grade_allin, float(crow["Gem Rate (%)"]), p10_c, p9_c, FEE_CFG, target_margin_pct
                                    )
                                    gem_cushion = round(float(crow["Gem Rate (%)"]) - ev_d["be_gem"], 1) if ev_d["be_gem"] is not None else -99.0
                                    verdict = (
                                        "✅ GO" if (ev_d["ev_profit"] > 0 and ev_d["ev_margin"] >= target_margin_pct and p10_c > 0)
                                        else ("🟡 BORDERLINE" if (ev_d["ev_profit"] > 0 and p10_c > 0) else "🛑 PASS")
                                    )
                                    scored.append({
                                        "Verdict": verdict,
                                        "Player": p_nm,
                                        "Set": resolved_set_name,
                                        "Card #": c_nm,
                                        "Gem Rate (%)": float(crow["Gem Rate (%)"]),
                                        "BE Gem (%)": ev_d["be_gem"],
                                        "Gem Cushion": gem_cushion if gem_cushion > -90 else None,
                                        "Raw Avg ($)": raw_c,
                                        "PSA 10 ($)": p10_c,
                                        "PSA 9 ($)": p9_c,
                                        "EV Profit ($)": ev_d["ev_profit"],
                                        "EV Margin (%)": ev_d["ev_margin"],
                                        "Max Raw Buy ($)": ev_d["max_raw_buy"],
                                        "PSA10 30d Sales": p10_vel,
                                    })
                                except Exception as e:
                                    scored.append({
                                        "Verdict": f"Err: {str(e)[:40]}",
                                        "Player": p_nm, "Set": resolved_set_name, "Card #": c_nm,
                                        "Gem Rate (%)": float(crow["Gem Rate (%)"]),
                                        "BE Gem (%)": None, "Gem Cushion": None,
                                        "Raw Avg ($)": 0.0, "PSA 10 ($)": 0.0, "PSA 9 ($)": 0.0,
                                        "EV Profit ($)": 0.0, "EV Margin (%)": 0.0, "Max Raw Buy ($)": 0.0, "PSA10 30d Sales": 0,
                                    })
                                prog.progress((step_i + 1) / len(top_slice), text=f"Scored {step_i + 1}/{len(top_slice)}: {p_nm}")
                            prog.empty()
                            st.session_state["tab3_batch_scores"] = scored

                if st.session_state.get("tab3_batch_scores"):
                    st.markdown("#### 🎯 Batch-Scored Grading Targets")
                    df_bs = pd.DataFrame(st.session_state["tab3_batch_scores"]).sort_values(by="EV Profit ($)", ascending=False)
                    st.dataframe(
                        df_bs,
                        column_config={
                            "Gem Rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
                            "BE Gem (%)": st.column_config.NumberColumn(format="%.1f%%"),
                            "Gem Cushion": st.column_config.NumberColumn(format="%+.1f%%"),
                            "Raw Avg ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "PSA 10 ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "PSA 9 ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "EV Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                            "EV Margin (%)": st.column_config.NumberColumn(format="%.1f%%"),
                            "Max Raw Buy ($)": st.column_config.NumberColumn(format="$%.2f"),
                        },
                        hide_index=True,
                        use_container_width=True,
                    )
                    go_rows = df_bs[df_bs["EV Profit ($)"] > 0]
                    if not go_rows.empty:
                        if st.button(f"➕ Add All {len(go_rows)} Positive-EV Targets to Watchlist", key="btn_t3_add_go"):
                            for _, gr_row in go_rows.iterrows():
                                add_to_watchlist({
                                    "Active": True,
                                    "Strategy": "Buy Raw -> PSA",
                                    "Player": gr_row["Player"],
                                    "Set": gr_row["Set"],
                                    "Card #": gr_row["Card #"],
                                    "Parallel Mode": "Base Only" if base_only_f else "All Parallels",
                                    "Specific Parallel": "",
                                    "Hunt Condition": "Raw (Ungraded)",
                                    "Hunt Grade": "",
                                    "Est. Exit ($)": gr_row["PSA 10 ($)"],
                                    "Max Buy ($)": gr_row["Max Raw Buy ($)"],
                                    "Min Profit %": target_margin_pct,
                                    "Gem Rate (%)": gr_row["Gem Rate (%)"],
                                    "Notes": f"Discovery | PSA10 ${gr_row['PSA 10 ($)']:.0f} / PSA9 ${gr_row['PSA 9 ($)']:.0f}",
                                })
                            st.success(f"Saved {len(go_rows)} positive-EV target(s) to your Watchlist!")
            else:
                st.info("No cards matched your current Pop & Gem Rate thresholds. Lower Min Total Pop or Min Gem Rate, or inspect raw JSON below.")
                with st.expander("🔧 Raw /v1/psa/set Sample JSON (Debug)"):
                    raw_p = t3_set["raw"].get("data", t3_set["raw"]) if isinstance(t3_set["raw"], dict) else {}
                    c_list = raw_p.get("cards") or raw_p.get("items") or [] if isinstance(raw_p, dict) else []
                    st.json(c_list[:3] if isinstance(c_list, list) and c_list else t3_set["raw"])

    # --- Sub-Tab 3B: Sport-Wide Liquidity Leaderboard ---
    with disc_sub2:
        lq1, lq2, lq3, lq4 = st.columns([1.5, 1, 1, 1.5])
        with lq1:
            liq_sport = st.selectbox("Sport Category", ["football", "baseball", "basketball", "hockey", "soccer"], index=0, key="t3_sport")
        with lq2:
            liq_grader = st.selectbox("Grader Filter", ["PSA", "BGS", "SGC", "All"], index=0, key="t3_lgr")
        with lq3:
            liq_grade = st.text_input("Grade Filter (Opt)", value="10", key="t3_lgd")
        with lq4:
            st.write("")
            st.write("")
            if st.button("Pull Sport Liquidity Feed (1 Credit)", type="primary", key="btn_t3_liq"):
                if not COMPSNIPER_API_KEY:
                    st.error("Add COMPSNIPER_API_KEY first.")
                else:
                    try:
                        with st.spinner("Fetching 250 recent sales from /v1/alt/recent-sales..."):
                            rec_json, quota = fetch_alt_recent_sales_cached(
                                COMPSNIPER_API_KEY, category=liq_sport, count=250, grader=liq_grader, grade=liq_grade
                            )
                            st.session_state["last_quota"] = quota
                            st.session_state["tab3_alt_recent"] = rec_json
                    except Exception as e:
                        st.error(str(e))

        if st.session_state.get("tab3_alt_recent") is not None:
            df_liq, df_liq_raw = parse_alt_recent_sales(st.session_state["tab3_alt_recent"])
            if not df_liq.empty:
                st.caption(f"Grouped **{len(df_liq_raw)}** recent **{liq_sport.title()}** sales into **{len(df_liq)}** unique cards (sorted by highest sales velocity).")
                st.dataframe(
                    df_liq.head(50),
                    column_config={
                        "Median ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Low ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "High ($)": st.column_config.NumberColumn(format="$%.2f"),
                    },
                    hide_index=True,
                    use_container_width=True,
                )
            else:
                st.warning("No grouped recent sales parsed from /v1/alt/recent-sales. Inspect debug JSON below.")
            with st.expander("🔧 Raw /v1/alt/recent-sales JSON (Debug)"):
                st.json(st.session_state["tab3_alt_recent"])


# =====================================================================
# TAB 4: LIVE BIN & AUCTION FLIP HUNTER (FREE EBAY BROWSE API)
# =====================================================================
with tab4:
    st.caption(
        "Hunts live **Buy It Now**, **Stale Best Offer**, and **24-Hour Auction** deals across your saved Watchlist using the **free eBay Browse API** "
        "(**0 CompSniper credits**), enforcing your **≥ 10% net profit** floor after all eBay Store, Promoted, shipping/handling, and buyer-tax fee-basis costs."
    )

    # --- Interactive Watchlist Editor ---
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
            st.caption("Download your Watchlist CSV in the sidebar anytime so it persists across Streamlit Cloud reboots.")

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
        # Sync editor edits back into session_state
        st.session_state["watchlist"] = normalize_watchlist_df(edited_wl).to_dict(orient="records")

    # --- Hunter Controls ---
    st.subheader("⚙️ Live Deal Hunter Rules")
    hc1, hc2, hc3, hc4 = st.columns(4)
    with hc1:
        hunt_min_profit_pct = st.slider("Min Net Profit Floor (%)", min_value=5, max_value=35, value=10, step=1, key="t4_min_prof")
    with hc2:
        hunt_profit_basis = st.radio("10% Floor Basis", ["Net Margin", "ROI"], horizontal=True, key="t4_basis",
                                     help="Net Margin = Profit / Exit Price. ROI = Profit / Buy Cost.")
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

                    # Determine effective Max Buy ($)
                    if w_strat == "Buy Raw -> PSA" or not recalc_flip_max or w_exit <= 0:
                        eff_max_buy = w_saved_max
                    else:
                        eff_max_buy = calc_max_buy_for_target(
                            w_exit, float(hunt_min_profit_pct), FEE_CFG,
                            profit_basis=hunt_profit_basis, is_raw_item=is_raw_hunt
                        )

                    card_label = " ".join(p for p in [w_set, w_player, f"#{w_num}" if w_num else "", w_spec, w_grade if not is_raw_hunt else "Raw"] if p)
                    q_live = build_scrape_query(
                        w_player, w_set, w_num, w_pmode, w_spec,
                        DEFAULT_BASE_EXCLUDES if w_pmode == "Base Only" else "auto, autograph, printing plate",
                        force_grade="RAW_ONLY" if is_raw_hunt else w_grade
                    )

                    try:
                        # 1. Fixed Price (BIN / Best Offer)
                        bin_resp = search_browse_api(token, q_live, filter_str="buyingOptions:{FIXED_PRICE}", sort="newlyListed", limit=60)
                        for it in bin_resp.get("itemSummaries", []):
                            title = it.get("title", "")
                            if not matches_card_identity(
                                title, w_pmode, w_spec,
                                DEFAULT_BASE_EXCLUDES if w_pmode == "Base Only" else "auto, autograph, printing plate",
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

                            flags = []
                            if is_instant:
                                flags.append("🟢 INSTANT BUY")
                            else:
                                flags.append("🟡 SEND OFFER")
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

                        # 2. Auctions Ending Within Window
                        auc_resp = search_browse_api(
                            token, q_live,
                            filter_str=f"buyingOptions:{{AUCTION}},itemEndDate:[..{end_window}]",
                            sort="endingSoonest", limit=50
                        )
                        for it in auc_resp.get("itemSummaries", []):
                            title = it.get("title", "")
                            if not matches_card_identity(
                                title, w_pmode, w_spec,
                                DEFAULT_BASE_EXCLUDES if w_pmode == "Base Only" else "auto, autograph, printing plate",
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
