from collections import defaultdict
from datetime import datetime, timezone
import re
import uuid
from fastapi import HTTPException
from sqlalchemy import or_, select
from models.classification import LineItemClassification as Mapping
from models.deal import Deal
from models.local_t12 import T12MemoryScope, T12Profile
from services.seed_classifications import THE_21_CATEGORIES, gate_account_code, normalize
from services.t12_profiles import code_key, compatible


def effective_scope(scope, profile):
    if scope not in ("project", "compatible"):
        raise HTTPException(422, "Choose this project or compatible statements.")
    return scope if profile else "project"


def _keys(item):
    if isinstance(item, dict):
        return (normalize(item.get("name") or ""), item.get("account_code"))
    return (normalize(item.line_item_name), item.account_code)


class HumanMappings:

    def __init__(self):
        self.project_pairs = defaultdict(list)
        self.project_labels = defaultdict(list)
        self.project_codes = defaultdict(list)
        self.shared_pairs = defaultdict(list)
        self.incoming_labels = defaultdict(set)
        self.incoming_codes = defaultdict(set)
        self.by_name = defaultdict(set)
        self.related_profiles = set()

    @classmethod
    async def load(cls, tenant_id, db, *, deal_id=None, profile=None, items=()):
        memory = cls()
        if not deal_id:
            return memory
        for item in items:
            name, code = _keys(item)
            memory.incoming_labels[name].add(code_key(code))
            if code:
                memory.incoming_codes[code_key(code)].add(name)
        eligible = Mapping.deal_id == deal_id
        if profile:
            charts = await db.scalars(select(T12Profile).where(T12Profile.layout == profile.layout))
            ids = []
            current = set(profile.chart)
            for old in charts:
                if compatible(profile, old):
                    ids.append(old.id)
                common = len(current.intersection(old.chart))
                if common >= 2 and 2 * common >= max(len(current), len(old.chart)):
                    memory.related_profiles.add(old.id)
            eligible = or_(
                eligible,
                (T12MemoryScope.scope == "compatible") & T12MemoryScope.profile_id.in_(ids),
            )
        rows = await db.execute(
            select(Mapping, T12MemoryScope, Deal.name)
            .join(T12MemoryScope, T12MemoryScope.classification_id == Mapping.id)
            .outerjoin(Deal, (Deal.id == Mapping.deal_id) & (Deal.created_by == tenant_id))
            .where(
                Mapping.tenant_id == tenant_id,
                Mapping.classification_source == "human",
                T12MemoryScope.scope.in_(("compatible", "project")),
                eligible,
            )
            .order_by(Mapping.confirmed_at.desc(), Mapping.id)
        )
        for mapping, policy, project_name in rows:
            name = normalize(mapping.original_line_item)
            if not name or mapping.assigned_category not in THE_21_CATEGORIES:
                continue
            entry = (mapping, policy, project_name)
            pair = (policy.code_hash, name)
            if mapping.deal_id == deal_id:
                memory.project_pairs[pair].append(entry)
                memory.project_labels[name].append(entry)
                if code := gate_account_code(mapping.account_code):
                    memory.project_codes[code].append(entry)
            else:
                memory.shared_pairs[pair].append(entry)
        for item in items:
            name, code = _keys(item)
            if choices := memory.candidates(name, code):
                memory.by_name[name].update(choices)
        return memory

    def _resolve(self, name, account_code):
        label = normalize(name or "")
        key = (code_key(account_code), label)
        if exact := self.project_pairs.get(key):
            return ("project", exact)
        by_label = [
            entry
            for entry in self.project_labels.get(label, [])
            if len(self.incoming_labels[label]) == 1
            and entry[1].code_hash not in self.incoming_codes
        ]
        code = gate_account_code(account_code)
        by_code = (
            self.project_codes.get(code, [])
            if code and len(self.incoming_codes[key[0]]) == 1
            else []
        )
        if by_label:
            return ("project", by_label + by_code)
        if by_code:
            tokens = set(re.findall("\\w{4,}", label)) - {"other", "expense", "expenses", "income"}
            if any(
                (
                    policy.profile_id in self.related_profiles
                    or tokens.intersection(re.findall("\\w{4,}", row.normalized_line_item))
                    for row, policy, _ in by_code
                )
            ):
                return ("project", by_code)
        return ("compatible", self.shared_pairs.get(key, []))

    def candidates(self, name, account_code):
        _, rows = self._resolve(name, account_code)
        return {row.assigned_category for row, _, _ in rows}

    def describe(self, source, output):
        origin, rows = self._resolve(source.line_item_name, source.account_code)
        if {row.assigned_category for row, _, _ in rows} == {source.final_category}:
            output.remembered = True
            output.memory_origin = origin
            _, policy, output.memory_project_name = rows[0]
            output.memory_scope = policy.scope


async def project_rows(db, tenant_id, deal_id):
    rows = await db.execute(
        select(Mapping, T12MemoryScope)
        .join(T12MemoryScope, T12MemoryScope.classification_id == Mapping.id)
        .where(
            Mapping.tenant_id == tenant_id,
            Mapping.deal_id == deal_id,
            Mapping.classification_source == "human",
        )
    )
    index = defaultdict(list)
    for mapping, policy in rows:
        index[mapping.normalized_line_item, policy.code_hash].append((mapping, policy))
    return index


async def write_decisions(
    db,
    index,
    user_id,
    deal_id,
    profile,
    scope,
    label,
    code,
    categories,
    reason,
    *,
    unique_label=True,
):
    norm = normalize(label)
    key = (norm, code_key(code))
    old = index[key]
    if not old and unique_label and code:
        old = index.pop((norm, None), [])
    if len(categories) > 1 and any((policy.scope == "project" for _, policy in old)):
        scope = "project"
    now = datetime.now(timezone.utc)
    assigned = []
    for category in sorted(categories):
        if old:
            row, policy = old.pop()
        else:
            row = Mapping(
                id=uuid.uuid4(),
                tenant_id=user_id,
                normalized_line_item=norm,
                classification_source="human",
                deal_id=deal_id,
            )
            db.add(row)
            policy = T12MemoryScope(classification_id=row.id, code_hash=key[1])
        row.original_line_item = label
        row.assigned_category = category
        row.account_code = gate_account_code(code)
        row.source_format = "desk_gl" if row.account_code else "broker"
        row.confirmed_by = user_id
        row.confirmed_at = now
        row.confidence = 1.0
        row.override_reason = reason
        policy.code_hash = key[1]
        policy.scope = effective_scope(scope, profile)
        policy.profile_id = profile.id if profile else None
        assigned.append((row, policy))
    for duplicate, _ in old:
        await db.delete(duplicate)
    index[key] = assigned
    await db.flush()
    db.add_all([policy for _, policy in assigned])


async def remember_choices(db, session, items, selected, user_id, reason, profile, scope):
    if not selected:
        return
    index = await project_rows(db, session.tenant_id, session.deal_id)
    by_pair = defaultdict(set)
    current = defaultdict(set)
    for other in items:
        name, code = _keys(other)
        current[name].add(code_key(code))
        if name and other.match_type == "human_override" and other.final_category:
            by_pair[name, code_key(code)].add(other.final_category)
    for item in selected:
        name, code = _keys(item)
        if not name or not item.final_category:
            continue
        if categories := by_pair.pop((name, code_key(code)), None):
            await write_decisions(
                db,
                index,
                user_id,
                session.deal_id,
                profile,
                scope,
                item.line_item_name,
                code,
                categories,
                reason,
                unique_label=len(current[name]) == 1,
            )
