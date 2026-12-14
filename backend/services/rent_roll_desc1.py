from __future__ import annotations
import asyncio
import json
import re
from typing import Optional
from config import settings

if settings.LLM_PROVIDER != "local":
    import anthropic
from services.llm_service import TruncatedResponseError

PICK_LIST_BASES = (
    "Studio",
    "Studio Loft",
    "1 BR / 1 BA",
    "2 BR / 1 BA",
    "2 BR / 2 BA",
    "3 BR / 1 BA",
    "3 BR / 2 BA",
    "3 BR / 3 BA",
)
_BASES_SET = set(PICK_LIST_BASES)
_SEP = " - "


class Desc1ValidationError(ValueError):
    pass


def parse_desc1(value) -> tuple[str, Optional[str]]:
    if value is None:
        raise Desc1ValidationError(
            "Desc1 value is None — a floor-plan label must be a string, refused rather than coerced to a base."
        )
    if not isinstance(value, str):
        raise Desc1ValidationError(
            f"Desc1 value {value!r} is not a string (got {type(value).__name__}) — refused rather than coerced."
        )
    stripped = value.strip()
    if not stripped:
        raise Desc1ValidationError(
            f"Desc1 value {value!r} is empty or whitespace-only — no base to validate against the pick list."
        )
    if stripped in _BASES_SET:
        return (stripped, None)
    if _SEP in stripped:
        base, qualifier = stripped.split(_SEP, 1)
        base = base.strip()
        if base in _BASES_SET:
            if qualifier == "":
                raise Desc1ValidationError(
                    f"Desc1 value {value!r} has a separator ' - ' but no qualifier text after it — empty qualifiers are refused."
                )
            return (base, qualifier)
        raise Desc1ValidationError(
            f"Desc1 value {value!r}: base {base!r} is not one of the {len(PICK_LIST_BASES)} pick-list values {PICK_LIST_BASES} — refused rather than guessed."
        )
    raise Desc1ValidationError(
        f"Desc1 value {value!r} is not one of the {len(PICK_LIST_BASES)} pick-list values {PICK_LIST_BASES}, and carries no ' - ' qualifier separator — refused rather than guessed."
    )


def unit_types_needing_desc1(
    extraction: dict, existing_mapping: Optional[dict] = None
) -> list[dict]:
    existing_mapping = existing_mapping or {}
    units = extraction.get("unit_mix") or []
    by_type: "dict[str, list[dict]]" = {}
    order: list[str] = []
    for u in units:
        t = u.get("unit_type")
        if t not in by_type:
            by_type[t] = []
            order.append(t)
        by_type[t].append(u)
    rows: list[dict] = []
    for t in order:
        if t in existing_mapping:
            continue
        recs = by_type[t]
        sfs = [r["sf"] for r in recs if r.get("sf") is not None]
        mkts = [r["market_rent"] for r in recs if r.get("market_rent") is not None]
        seen = []
        for r in recs:
            un = r.get("unit_number")
            if un is not None and un not in seen:
                seen.append(un)
        rows.append(
            {
                "unit_type": t,
                "unit_count": len(recs),
                "avg_sf": sum(sfs) / len(sfs) if sfs else None,
                "avg_market_rent": sum(mkts) / len(mkts) if mkts else None,
                "sample_units": seen,
            }
        )
    return rows


async def save_desc1_mapping(session, deal_id, mapping: dict) -> None:
    from sqlalchemy import select
    from models.deal import Deal

    for code, value in mapping.items():
        try:
            parse_desc1(value)
        except Desc1ValidationError as e:
            raise Desc1ValidationError(f"code {code!r}: {e}") from None
    deal = (await session.execute(select(Deal).where(Deal.id == deal_id))).scalar_one()
    deal.desc1_mapping = dict(mapping)
    deal.desc1_claude_suggestions = None


async def load_desc1_mapping(session, deal_id) -> dict:
    from sqlalchemy import select
    from models.deal import Deal

    deal = (await session.execute(select(Deal).where(Deal.id == deal_id))).scalar_one()
    return dict(deal.desc1_mapping) if deal.desc1_mapping else {}


_NXN_RE = re.compile("(\\d)\\s*x\\s*(\\d)", re.IGNORECASE)
_STUDIO_RE = re.compile("\\b(?:stu(?:dio)?|st)\\b", re.IGNORECASE)
_LOFT_RE = re.compile("\\bloft\\b", re.IGNORECASE)
_BED_BATH_TO_BASE = {
    (1, 1): "1 BR / 1 BA",
    (2, 1): "2 BR / 1 BA",
    (2, 2): "2 BR / 2 BA",
    (3, 1): "3 BR / 1 BA",
    (3, 2): "3 BR / 2 BA",
    (3, 3): "3 BR / 3 BA",
}


def _base_from_code(code) -> tuple[bool, Optional[str]]:
    if not isinstance(code, str):
        return (False, None)
    normalized = code.strip().lower()
    if not normalized:
        return (False, None)
    if _STUDIO_RE.search(normalized):
        base = "Studio Loft" if _LOFT_RE.search(normalized) else "Studio"
        return (True, base)
    m = _NXN_RE.search(normalized)
    if m:
        beds, baths = (int(m.group(1)), int(m.group(2)))
        return (True, _BED_BATH_TO_BASE.get((beds, baths)))
    return (False, None)


def suggest_desc1_labels(candidates: list[dict]) -> dict:
    suggestions: dict[str, str] = {}
    for cand in candidates:
        code = cand.get("unit_type")
        if code is None:
            continue
        matched, base = _base_from_code(code)
        if matched:
            if base is None:
                continue
        else:
            sf = cand.get("avg_sf")
            if isinstance(sf, bool) or not isinstance(sf, (int, float)):
                continue
            if 550 <= sf < 800:
                base = "1 BR / 1 BA"
            else:
                continue
        try:
            parse_desc1(base)
        except Desc1ValidationError:
            continue
        suggestions[code] = base
    return suggestions


_QUALIFIED_SEP = " - "


def _extract_valid_base(raw) -> Optional[str]:
    try:
        base, _qualifier = parse_desc1(raw)
    except Desc1ValidationError:
        return None
    return base


def _build_claude_desc1_prompt(
    gap_candidates: list[dict], placed_examples: Optional[list[dict]] = None
) -> tuple[str, str]:
    bases_list = ", ".join(PICK_LIST_BASES)
    system = f"""You are labeling multifamily apartment floor plans. For each vendor unit-type code below, decide which floor-plan label it represents, using ONLY the unit count, average square footage, and average market rent given as evidence.\n\nYou must answer using ONLY these exact strings, verbatim: {bases_list}.\n\nIf a code's evidence does not let you confidently place it into exactly one of these labels, OMIT that code from your answer entirely — an incorrect label is worse than no label, so do not guess, and do not add a qualifier, percentage, or any other text to the label.\n\nReturn ONLY valid JSON, no markdown, no explanation, no preamble: {{"CODE": "one of the exact labels above", ...}}. Every code you are unsure about should simply be left out of the object."""
    rows = [
        {
            "unit_type": c.get("unit_type"),
            "unit_count": c.get("unit_count"),
            "avg_sf": c.get("avg_sf"),
            "avg_market_rent": c.get("avg_market_rent"),
            "sample_units": c.get("sample_units"),
        }
        for c in gap_candidates
    ]
    example_rows = [
        {
            "unit_type": ex.get("unit_type"),
            "known_label": ex.get("known_label"),
            "unit_count": ex.get("unit_count"),
            "avg_sf": ex.get("avg_sf"),
            "avg_market_rent": ex.get("avg_market_rent"),
        }
        for ex in placed_examples or []
    ]
    examples_block = ""
    if example_rows:
        examples_block = f"ALREADY-KNOWN examples from this SAME property — these codes are already confidently labelled (by a separate, exact bed/bath heuristic, not by you) and are shown only as reference evidence of this property's own naming convention. They are NOT part of the question — do not re-answer them, and do not let this square-footage evidence override what a code's own bed/bath tokens state on the codes you ARE being asked about:\n{json.dumps(example_rows, indent=2)}\n\n"
    user = f"{examples_block}Unit-type codes needing a floor-plan label, with their evidence:\n{json.dumps(rows, indent=2)}\n\nLabel every code you can confidently place. Leave out any code you are unsure about rather than guessing."
    return (system, user)


def _categorize_llm_error(exc: Exception) -> dict:
    if settings.LLM_PROVIDER == "local":
        return {
            "category": "unavailable",
            "message": "Local suggestions unavailable. Manual floor plan mapping still works.",
        }
    if isinstance(exc, anthropic.AuthenticationError):
        return {
            "category": "auth",
            "message": "The AI suggestion service rejected the request because of an authentication problem. Check the configured API key.",
        }
    if isinstance(exc, anthropic.RateLimitError):
        return {
            "category": "rate_limit",
            "message": "The AI suggestion service is rate-limited right now. Wait a minute and try again.",
        }
    if isinstance(exc, TruncatedResponseError):
        return {
            "category": "truncated",
            "message": "The AI suggestion service's response was cut off before it finished. Try again.",
        }
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return {
            "category": "timeout",
            "message": "The AI suggestion service did not respond in time. Try again.",
        }
    if isinstance(exc, json.JSONDecodeError):
        return {
            "category": "invalid_response",
            "message": "The AI suggestion service returned a response that could not be understood. Try again.",
        }
    return {
        "category": "invalid_response",
        "message": "The AI suggestion call failed unexpectedly. Try again.",
    }


async def _suggest_with_claude_core(
    candidates: list[dict], llm_service
) -> tuple[dict, str, Optional[dict]]:
    heuristic = suggest_desc1_labels(candidates)
    gaps = [
        c
        for c in candidates
        if c.get("unit_type") is not None and c.get("unit_type") not in heuristic
    ]
    if not gaps:
        return (dict(heuristic), "not_needed", None)
    placed_examples = [
        {
            "unit_type": c.get("unit_type"),
            "known_label": heuristic[c["unit_type"]],
            "unit_count": c.get("unit_count"),
            "avg_sf": c.get("avg_sf"),
            "avg_market_rent": c.get("avg_market_rent"),
        }
        for c in candidates
        if c.get("unit_type") in heuristic
    ]
    system, user = _build_claude_desc1_prompt(gaps, placed_examples)
    try:
        response = await llm_service.complete_json_with_retry(system, user, max_tokens=2048)
    except Exception as exc:
        return (dict(heuristic), "failed", _categorize_llm_error(exc))
    result = dict(heuristic)
    if isinstance(response, dict):
        gap_codes = {c["unit_type"] for c in gaps}
        for code in gap_codes:
            if code not in response:
                continue
            base = _extract_valid_base(response[code])
            if base is not None:
                result[code] = base
    return (result, "ok", None)


async def suggest_desc1_labels_with_claude(candidates: list[dict], llm_service) -> dict:
    result, _status, _error = await _suggest_with_claude_core(candidates, llm_service)
    return result


def _human_bases(human_mapping: dict) -> dict:
    bases: dict[str, str] = {}
    for code, raw in human_mapping.items():
        try:
            base, _qualifier = parse_desc1(raw)
        except Desc1ValidationError:
            continue
        bases[code] = base
    return bases


async def _suggest_with_claude_core_and_human(
    candidates: list[dict], llm_service, human_mapping: dict
) -> tuple[dict, str, Optional[dict]]:
    heuristic = suggest_desc1_labels(candidates)
    human_bases = _human_bases(human_mapping)
    gaps = [
        c
        for c in candidates
        if c.get("unit_type") is not None
        and c.get("unit_type") not in heuristic
        and (c.get("unit_type") not in human_bases)
    ]
    if not gaps:
        result = dict(heuristic)
        result.update(human_bases)
        return (result, "not_needed", None)
    placed_examples = []
    for c in candidates:
        code = c.get("unit_type")
        if code in human_mapping:
            known_label = human_mapping[code]
        elif code in heuristic:
            known_label = heuristic[code]
        else:
            continue
        placed_examples.append(
            {
                "unit_type": code,
                "known_label": known_label,
                "unit_count": c.get("unit_count"),
                "avg_sf": c.get("avg_sf"),
                "avg_market_rent": c.get("avg_market_rent"),
            }
        )
    system, user = _build_claude_desc1_prompt(gaps, placed_examples)
    try:
        response = await llm_service.complete_json_with_retry(system, user, max_tokens=2048)
    except Exception as exc:
        return (dict(heuristic), "failed", _categorize_llm_error(exc))
    result = dict(heuristic)
    if isinstance(response, dict):
        gap_codes = {c["unit_type"] for c in gaps}
        for code in gap_codes:
            if code not in response:
                continue
            base = _extract_valid_base(response[code])
            if base is not None:
                result[code] = base
    result.update(human_bases)
    return (result, "ok", None)


async def desc1_suggestions_for_deal_with_status(
    session, deal_id, candidates: list[dict], llm_service, refresh: bool = False
) -> tuple[dict, str, Optional[dict]]:
    from sqlalchemy import select
    from models.deal import Deal

    deal = (await session.execute(select(Deal).where(Deal.id == deal_id))).scalar_one()
    if not refresh and deal.desc1_claude_suggestions is not None:
        cached = deal.desc1_claude_suggestions
        if isinstance(cached, dict) and isinstance(cached.get("suggestions"), dict):
            return (dict(cached["suggestions"]), "ok", None)
    human_mapping = dict(deal.desc1_mapping) if deal.desc1_mapping else {}
    result, status, error = await _suggest_with_claude_core_and_human(
        candidates, llm_service, human_mapping
    )
    if status != "failed":
        deal.desc1_claude_suggestions = {"suggestions": dict(result)}
    return (result, status, error)


async def desc1_suggestions_for_deal(
    session, deal_id, candidates: list[dict], llm_service, refresh: bool = False
) -> dict:
    result, _status, _error = await desc1_suggestions_for_deal_with_status(
        session, deal_id, candidates, llm_service, refresh=refresh
    )
    return result
