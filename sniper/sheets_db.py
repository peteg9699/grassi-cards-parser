import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import gspread
import pandas as pd

# Exact tab names in "Grassi Cards Sniper DB"
TAB_WATCHLIST = "Watchlist"
TAB_QUEUE = "Sniper_Queue"
TAB_COMP_CACHE = "Comp_Cache"
TAB_SEEN = "Seen_Items"

WATCHLIST_HEADERS = [
    "Active", "Strategy", "Player", "Set", "Card #", "Parallel Mode",
    "Specific Parallel", "Hunt Condition", "Hunt Grade", "Est. Exit ($)",
    "Max Buy ($)", "Min Profit %", "Gem Rate (%)", "Notes", "Updated",
]

QUEUE_HEADERS = [
    "Status", "Lane", "Item ID", "Title", "Parsed Card", "Grader", "Grade",
    "Confidence", "Exit Channel", "Comp Source", "Comp Count",
    "Est. Exit ($)", "Current Bid ($)", "Inbound Ship ($)", "Max Bid ($)",
    "Headroom ($)", "Est. Profit ($)", "Fee ($)", "Bids", "Ends (UTC)",
    "Time Left", "Seller", "URL", "Image URL", "Found At (UTC)",
]

COMP_CACHE_HEADERS = [
    "Card Key", "Query Used", "Comp Count", "Median ($)", "Low ($)", "High ($)",
    "Sales 30d", "Updated At (UTC)",
]

SEEN_HEADERS = [
    "Item ID", "Lane", "Outcome", "Note", "Seen At (UTC)",
]


def _load_service_account_dict(streamlit_secrets: Any = None) -> dict:
    """
    Loads Google Service Account credentials from either:
    1) GitHub Actions / local env var GOOGLE_SERVICE_ACCOUNT_JSON (raw JSON string)
    2) Streamlit Secrets [gcp_service_account] TOML table or GOOGLE_SERVICE_ACCOUNT_JSON string
    """
    env_raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if env_raw:
        return json.loads(env_raw)

    if streamlit_secrets is not None:
        if "gcp_service_account" in streamlit_secrets:
            return dict(streamlit_secrets["gcp_service_account"])
        if "GOOGLE_SERVICE_ACCOUNT_JSON" in streamlit_secrets:
            raw_val = streamlit_secrets["GOOGLE_SERVICE_ACCOUNT_JSON"]
            return dict(raw_val) if isinstance(raw_val, dict) else json.loads(str(raw_val))

    raise RuntimeError(
        "Missing Google Service Account credentials. Set GOOGLE_SERVICE_ACCOUNT_JSON "
        "(GitHub Actions) or [gcp_service_account] (Streamlit Secrets)."
    )


class SniperSheetsDB:
    def __init__(self, sheet_id: str, streamlit_secrets: Any = None):
        if not sheet_id or not sheet_id.strip():
            raise RuntimeError("Missing GSHEET_ID.")
        creds = _load_service_account_dict(streamlit_secrets)
        self.client = gspread.service_account_from_dict(creds)
        self.sh = self.client.open_by_key(sheet_id.strip())
        self._ensure_tabs_and_headers()

    def _get_or_init_ws(self, title: str, headers: list[str]):
        try:
            ws = self.sh.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = self.sh.add_worksheet(title=title, rows=1000, cols=len(headers) + 2)
        first_row = ws.row_values(1)
        if not first_row:
            ws.update(values=[headers], range_name="A1")
        return ws

    def _ensure_tabs_and_headers(self):
        self.ws_watchlist = self._get_or_init_ws(TAB_WATCHLIST, WATCHLIST_HEADERS)
        self.ws_queue = self._get_or_init_ws(TAB_QUEUE, QUEUE_HEADERS)
        self.ws_comps = self._get_or_init_ws(TAB_COMP_CACHE, COMP_CACHE_HEADERS)
        self.ws_seen = self._get_or_init_ws(TAB_SEEN, SEEN_HEADERS)

    # --- Watchlist (shared with Tab 4 & Lane 1 worker) ---
    def load_watchlist(self) -> list[dict]:
        records = self.ws_watchlist.get_all_records()
        cleaned = []
        for r in records:
            if not str(r.get("Player", "")).strip():
                continue
            r["Active"] = str(r.get("Active", "TRUE")).strip().upper() in ("TRUE", "1", "YES")
            cleaned.append(r)
        return cleaned

    def save_watchlist(self, rows: list[dict]):
        values = [WATCHLIST_HEADERS]
        for r in rows:
            if not str(r.get("Player", "")).strip():
                continue
            values.append([r.get(col, "") for col in WATCHLIST_HEADERS])
        self.ws_watchlist.clear()
        self.ws_watchlist.update(values=values, range_name="A1")

    # --- Seen Items (prevents re-paying Gemini/CompSniper for same eBay ID) ---
    def load_seen_ids(self) -> set[str]:
        col_vals = self.ws_seen.col_values(1)
        return {str(v).strip() for v in col_vals[1:] if str(v).strip()}

    def append_seen_items(self, rows: list[dict]):
        if not rows:
            return
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        batch = [
            [
                str(r.get("Item ID", "")).strip(),
                str(r.get("Lane", "")),
                str(r.get("Outcome", "")),
                str(r.get("Note", ""))[:120],
                now_iso,
            ]
            for r in rows
            if str(r.get("Item ID", "")).strip()
        ]
        if batch:
            self.ws_seen.append_rows(batch, value_input_option="USER_ENTERED")

    # --- Comp Cache (protects CompSniper credits; default 21-day freshness) ---
    def load_comp_cache(self, max_age_days: int = 21) -> dict[str, dict]:
        records = self.ws_comps.get_all_records()
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        cache: dict[str, dict] = {}
        for r in records:
            key = str(r.get("Card Key", "")).strip().lower()
            if not key:
                continue
            ts = str(r.get("Updated At (UTC)", "")).strip()
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
            except ValueError:
                continue
            cache[key] = {
                "card_key": key,
                "query_used": str(r.get("Query Used", "")),
                "comp_count": int(float(r.get("Comp Count") or 0)),
                "median": float(r.get("Median ($)") or 0.0),
                "low": float(r.get("Low ($)") or 0.0),
                "high": float(r.get("High ($)") or 0.0),
                "sales_30d": int(float(r.get("Sales 30d") or 0)),
                "updated_at": ts,
            }
        return cache

    def append_comp_cache_entries(self, entries: list[dict]):
        if not entries:
            return
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        batch = [
            [
                e["card_key"].lower(),
                e["query_used"],
                int(e["comp_count"]),
                round(float(e["median"]), 2),
                round(float(e["low"]), 2),
                round(float(e["high"]), 2),
                int(e.get("sales_30d", 0)),
                now_iso,
            ]
            for e in entries
        ]
        self.ws_comps.append_rows(batch, value_input_option="USER_ENTERED")

    # --- Sniper Queue (feeds Streamlit Tab 5) ---
    def load_queue_df(self) -> pd.DataFrame:
        records = self.ws_queue.get_all_records()
        if not records:
            return pd.DataFrame(columns=QUEUE_HEADERS)
        df = pd.DataFrame(records)
        for col in QUEUE_HEADERS:
            if col not in df.columns:
                df[col] = ""
        return df[QUEUE_HEADERS]

    def append_queue_deals(self, deals: list[dict]):
        if not deals:
            return
        batch = [[d.get(col, "") for col in QUEUE_HEADERS] for d in deals]
        self.ws_queue.append_rows(batch, value_input_option="USER_ENTERED")

    def save_queue_df(self, df: pd.DataFrame):
        out = df.copy()
        for col in QUEUE_HEADERS:
            if col not in out.columns:
                out[col] = ""
        out = out[QUEUE_HEADERS].fillna("")
        values = [QUEUE_HEADERS] + out.values.tolist()
        self.ws_queue.clear()
        self.ws_queue.update(values=values, range_name="A1")
