import json
import os
import time
from typing import Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class ParsedCard(BaseModel):
    item_id: str = Field(description="Exact legacy numeric eBay item_id from input.")
    is_valid_single: bool = Field(
        description="False if lot, break, mystery pack, reprint, custom, digital, damaged slab, or unidentifiable card."
    )
    rejection_reason: Optional[str] = Field(
        default=None, description="Short reason if is_valid_single is False."
    )
    sport: Literal["Baseball", "Basketball", "Football", "Other"]
    year: Optional[str] = Field(default=None, description="Release year, e.g. '2023' or '2023-24'.")
    player: Optional[str] = Field(default=None, description="Clean full player name, e.g. 'Shohei Ohtani'.")
    brand_set: Optional[str] = Field(default=None, description="Set name, e.g. 'Topps Chrome', 'Bowman Chrome', 'Panini Prizm'.")
    card_number: Optional[str] = Field(default=None, description="Card number without '#', e.g. '150' or 'BCP-12'.")
    parallel: str = Field(
        default="Base",
        description="Exact parallel/color (e.g. 'Base', 'Silver Prizm', 'Refractor', 'Blue /150').",
    )
    is_autograph: bool = False
    serial_to: Optional[int] = Field(default=None, description="Print run denominator if numbered, e.g. 99 or 150.")
    grader: Literal["PSA", "BGS", "SGC", "CGC", "RAW", "OTHER"]
    grade: Optional[str] = Field(default=None, description="Grade string, e.g. '10', '9', '9.5', or null if RAW.")
    confidence: float = Field(
        description="0.0 to 1.0 confidence that card identity, parallel, and grade are completely unambiguous."
    )
    compsniper_query: str = Field(
        description="Clean search string without hype words: '{year} {brand_set} {player} {card_number} {parallel if not Base} {grader} {grade}'."
    )


class BatchParseResult(BaseModel):
    cards: list[ParsedCard]


SYSTEM_PROMPT = """
You are a strict sports card listing normalizer for a reselling desk.
Parse each eBay auction title into structured fields.

Set is_valid_single=false for:
- Any multi-card lot (e.g., "lot of 3", "2x", "bundle"), box break, sealed pack/box, or mystery slab.
- Any reprint, RP, custom card, art card, digital/Bunt card, or cracked/damaged slab.
- Any listing with raw-hype phrasing like "PSA 10?", "PSA Ready", "Looks Gem Mint" (those are RAW, not graded).
- Any card where the player or set cannot be identified cleanly.

Rules:
- Never invent a card number or serial print run that does not appear in the title.
- Strip hype words (INVEST, SSP, EBAY 1/1, 🔥, GEM MINT, HOF, MVP, HOT, RARE) from compsniper_query.
- If a Prizm/Mosaic/Select/Chrome title is ambiguous about whether it is Base vs a Parallel, set confidence below 0.75.
- Always return one output object per input item_id.
"""


def normalize_card_key(card: ParsedCard) -> str:
    """Stable cache key for Comp_Cache deduplication."""
    parts = [
        (card.year or "").strip(),
        (card.brand_set or "").strip(),
        (card.player or "").strip(),
        (card.card_number or "").strip().lstrip("#"),
        (card.parallel or "Base").strip(),
        "AUTO" if card.is_autograph else "",
        f"/{card.serial_to}" if card.serial_to else "",
        f"{card.grader} {card.grade or ''}".strip(),
    ]
    return " ".join(p for p in parts if p).lower()


def parse_titles_in_batches(
    items: list[dict],
    api_key: str | None = None,
    model: str = DEFAULT_GEMINI_MODEL,
    batch_size: int = 20,
    pause_seconds: float = 1.0,
) -> dict[str, ParsedCard]:
    """
    items: list of dicts with keys 'item_id' and 'title'
    Returns dict mapping item_id -> ParsedCard.
    """
    key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY.")

    client = genai.Client(api_key=key)
    parsed_map: dict[str, ParsedCard] = {}

    for i in range(0, len(items), batch_size):
        chunk = items[i : i + batch_size]
        payload = [{"item_id": str(x["item_id"]), "title": str(x["title"])} for x in chunk]
        user_prompt = (
            "Parse the following eBay sports card titles into the required JSON schema:\n"
            + json.dumps(payload, ensure_ascii=False)
        )

        last_err = None
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=BatchParseResult,
                        temperature=0.0,
                    ),
                )
                result = BatchParseResult.model_validate_json(resp.text)
                for card in result.cards:
                    # Clamp confidence safely in Python rather than in JSON schema
                    card.confidence = max(0.0, min(1.0, float(card.confidence)))
                    parsed_map[str(card.item_id)] = card
                last_err = None
                break
            except Exception as err:
                last_err = err
                time.sleep(2.0 * (attempt + 1))

        if last_err is not None:
            raise RuntimeError(f"Gemini batch parse failed on chunk {i // batch_size + 1}: {last_err}")

        if i + batch_size < len(items) and pause_seconds > 0:
            time.sleep(pause_seconds)

    return parsed_map
