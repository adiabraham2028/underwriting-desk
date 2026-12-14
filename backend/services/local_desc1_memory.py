from collections import defaultdict
import hashlib
import json
from math import isfinite
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import func, select
from models.deal import Deal
from models.document import Document
from models.extraction import Extraction
from services.rent_roll_desc1 import Desc1ValidationError, parse_desc1, suggest_desc1_labels

_STORE = "_floor_plan_review"


def _evidence(extraction, details=None):
    if not isinstance(extraction, dict):
        return {}
    if details is None:
        details = _review(extraction).get("plan_details")
    areas = defaultdict(set)
    raw = {}
    for unit in extraction.get("unit_mix") or []:
        code = unit.get("unit_type") if isinstance(unit, dict) else None
        if not isinstance(code, str) or not code.strip():
            continue
        key = code.strip().casefold()
        raw[code] = key
        sf = unit.get("sf")
        valid = type(sf) in (int, float) and sf > 0 and isfinite(sf)
        areas[key].add(sf if valid else None)
    reliable = {}
    for code, key in raw.items():
        traits = details.get(" ".join(key.replace("_", " ").split())) if details is not None else ""
        if traits is not None and len(areas[key]) == 1 and (None not in areas[key]):
            reliable[code] = (key, next(iter(areas[key])), traits)
    return reliable


def _scope(layout):
    if not layout or not layout.get("headers"):
        return None
    payload = json.dumps([layout["family"], layout["headers"]], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _roll(deal_id):
    return (
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "rent_roll")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )


def _review(data):
    return (data or {}).get(_STORE) or {}


def _codes(data):
    return {unit.get("unit_type") for unit in data.get("unit_mix", []) if unit.get("unit_type")}


def _valid(label):
    try:
        parse_desc1(label)
    except Desc1ValidationError:
        return False
    return True


def _choices(data):
    review = _review(data)
    evidence = _evidence(data)
    grouped = defaultdict(set)
    for code, label in review.get("choices", {}).items():
        if code in evidence:
            grouped[evidence[code]].add(label)
    return {k: next(iter(v)) if len(v) == 1 else None for k, v in grouped.items()}


async def refresh_floor_plans(db, deal_id, extraction, layout):
    deal = await db.get(Deal, deal_id)
    scope = _scope(layout)
    details = (layout or {}).get("plan_details")
    evidence = _evidence(extraction, details)
    targets = set(evidence.values())
    history = {}
    share = None
    if scope and targets:
        query = (
            _roll(deal_id)
            .with_only_columns(Extraction.extracted_data)
            .limit(None)
            .execution_options(yield_per=2)
        )
        old = await db.stream_scalars(query)
        try:
            async for source in old:
                if _review(source).get("scope") == scope:
                    if share is None:
                        share = _review(source).get("sharing", "project")
                    for key, label in _choices(source).items():
                        if key in targets:
                            history.setdefault(key, label)
                    if len(history) == len(targets):
                        break
        finally:
            await old.close()
    inherited = {
        code: history[key]
        for code, key in evidence.items()
        if key in history and _valid(history[key])
    }
    prior = deal.desc1_mapping or {}
    held = sorted(set(_codes(extraction)) - set(inherited), key=str)
    old_codes = {c.casefold() for c in prior}
    stale = sorted((code for code in held if code.casefold() in old_codes))
    extraction[_STORE] = {
        "scope": scope,
        "sharing": share or "project",
        "plan_details": details,
        "revision": uuid4().hex,
        "choices": inherited,
        "inherited": sorted(inherited),
        "stale": stale,
    }
    deal.desc1_mapping = inherited
    deal.desc1_claude_suggestions = None
    messages = []
    if inherited:
        noun = "label" if len(inherited) == 1 else "labels"
        messages.append(
            f"Reused {len(inherited)} reviewed floor plan {noun} from this deal. Check them in Floor Plan Mapping."
        )
    if stale:
        messages.append(
            "Review floor plans again. The layout or plan details changed or are incomplete for "
            + ", ".join(stale[:12])
            + (" and others." if len(stale) > 12 else ".")
        )
    return " ".join(messages) or None


async def restore_floor_plans(db, deal):
    latest = await db.scalar(_roll(deal.id))
    choices = _review(latest.extracted_data if latest else None).get("choices", {})
    deal.desc1_mapping = {k: v for k, v in choices.items() if _valid(v)}
    deal.desc1_claude_suggestions = None


async def save_floor_plan_snapshot(db, deal_id, mapping, revision, scope):
    latest = await db.scalar(_roll(deal_id))
    pending = await db.scalar(
        select(Document.id)
        .where(
            Document.deal_id == deal_id,
            Document.document_type == "rent_roll",
            Document.extraction_status.in_(("pending", "processing")),
        )
        .limit(1)
    )
    if not latest or pending:
        raise HTTPException(409, "Wait for a completed rent roll before saving floor plans.")
    data = latest.extracted_data
    review = _review(data)
    if revision is not None and revision != review.get("revision"):
        raise HTTPException(
            409, "The rent roll or review changed. Reopen Floor Plan Mapping before saving."
        )
    present = _codes(data)
    if not set(mapping).issubset(present):
        raise HTTPException(422, "Save only plan codes found in the current rent roll.")
    previous = review.get("choices", {})
    choices = {code: mapping.get(code) for code in present if code in mapping or code in previous}
    updated = dict(
        review,
        revision=uuid4().hex,
        choices=choices,
        sharing=scope if review.get("scope") else "project",
        inherited=[c for c in review.get("inherited", []) if previous.get(c) == mapping.get(c)],
        stale=[c for c in review.get("stale", []) if c not in mapping],
    )
    latest.extracted_data = {**data, _STORE: updated}


def floor_plan_status(extraction):
    review = _review(extraction)
    return {
        "scope": review.get("sharing", "project"),
        "can_share": bool(review.get("scope")) and bool(_evidence(extraction)),
        "review_revision": review.get("revision"),
        "carried_codes": review.get("inherited", []),
        "review_codes": review.get("stale", []),
    }


async def saved_floor_plans(db, deal_id, extraction, current):
    review = _review(extraction)
    scope = review.get("scope")
    targets = {
        code: key
        for code, key in _evidence(extraction).items()
        if code not in current and code not in review.get("choices", {})
    }
    if not targets or not scope:
        return {}
    owner = (await db.get(Deal, deal_id)).created_by
    ranked = (
        select(
            Extraction.id,
            Extraction.deal_id,
            func.row_number()
            .over(partition_by=Extraction.deal_id, order_by=Extraction.created_at.desc())
            .label("n"),
        )
        .where(Extraction.document_type == "rent_roll")
        .subquery()
    )
    query = (
        select(Extraction.extracted_data)
        .join(ranked, ranked.c.id == Extraction.id)
        .join(Deal, Deal.id == Extraction.deal_id)
        .where(Deal.created_by == owner, Deal.id != deal_id, ranked.c.n == 1)
        .execution_options(yield_per=2)
    )
    choices = defaultdict(set)
    wanted = set(targets.values())
    async for source in await db.stream_scalars(query):
        if _review(source).get("scope") == scope and _review(source).get("sharing") == "compatible":
            for key, label in _choices(source).items():
                if key in wanted and label:
                    choices[key].add(label)
    suggestions = {}
    for code, key in targets.items():
        labels = choices.get(key)
        if not labels or len(labels) != 1:
            continue
        label = next(iter(labels))
        if not _valid(label):
            continue
        stated = suggest_desc1_labels([{"unit_type": code, "avg_sf": None}]).get(code)
        if not stated or stated == parse_desc1(label)[0]:
            suggestions[code] = label
    return suggestions
