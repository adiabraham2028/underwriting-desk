from collections import defaultdict
from hashlib import sha256
import json
import re
from sqlalchemy import select
from models.classification import ClassificationSession, ClassificationSessionItem
from models.local_t12 import T12Profile, T12SessionProfile
from services.seed_classifications import normalize


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def code_key(value):
    code = str(value or "").strip()
    return _digest(code) if code else None


def _headers(columns):
    tokens = []
    months = 0
    for title in columns:
        key = normalize(title or "")
        if key == "<month>":
            months += 1
            if months == 1:
                tokens.append("months")
            continue
        if months:
            tokens[-1] = f"{months} months"
            months = 0
        tokens.append(key)
    if months:
        tokens[-1] = f"{months} months"
    return tokens


def statement_profile(layout, line_items):
    if not layout or not layout.get("family") or (not layout.get("headers")):
        return None
    headers = _headers(layout["headers"])
    if not any(headers):
        return None
    shapes = set()
    pairs = set()
    for item in line_items:
        code = str(item.get("account_code") or "").strip()
        label = normalize(item.get("name") or "")
        if not label:
            continue
        shapes.add(re.sub("\\d", "#", code))
        pairs.add(_digest([code, label]))
    if not pairs:
        return None
    layout_id = _digest([1, layout["family"], headers, sorted(shapes)])
    chart = sorted(pairs)
    short = [s[:28] for s in headers if s]
    title = " · ".join(short[:5]) + (" …" if len(short) > 5 else "")
    return T12Profile(
        id=_digest([layout_id, chart]),
        layout=layout_id,
        chart=chart,
        description=f"{title} · {len(chart)} lines",
    )


def compatible(current, previous):
    if not current or not previous or current.layout != previous.layout:
        return False
    if current.id == previous.id:
        return True
    common = len(set(current.chart).intersection(previous.chart))
    return common >= 3 and common * 5 >= max(len(current.chart), len(previous.chart)) * 4


async def attach_profile(db, session_id, profile):
    if profile is None:
        return
    if await db.get(T12Profile, profile.id) is None:
        db.add(profile)
        await db.flush()
    db.add(T12SessionProfile(session_id=session_id, profile_id=profile.id))


async def for_session(db, session_id):
    return await db.scalar(
        select(T12Profile).join(T12SessionProfile).where(T12SessionProfile.session_id == session_id)
    )


async def target_context(db, deal_id):
    session_id = await db.scalar(
        select(ClassificationSession.id)
        .where(ClassificationSession.deal_id == deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    codes = defaultdict(set)
    if not session_id:
        return (None, codes)
    profile = await for_session(db, session_id)
    for name, code in await db.execute(
        select(
            ClassificationSessionItem.line_item_name, ClassificationSessionItem.account_code
        ).where(ClassificationSessionItem.session_id == session_id)
    ):
        codes[normalize(name)].add(code or None)
    return (profile, codes)
