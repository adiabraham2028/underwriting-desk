import os
import re

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTH_WORD = {m.lower(): i + 1 for i, m in enumerate(MONTH_LABELS)}
_MONTH_WORD.update(
    {
        "january": 1,
        "february": 2,
        "march": 3,
        "april": 4,
        "may": 5,
        "june": 6,
        "july": 7,
        "august": 8,
        "september": 9,
        "october": 10,
        "november": 11,
        "december": 12,
    }
)
_MON_YEAR = re.compile("^([A-Za-z]{3,9})\\.?\\s+(\\d{4})$")
_MDY = re.compile("^(\\d{1,2})/(\\d{1,2})/(\\d{4})$")
_ISO_DATE = re.compile("^(\\d{4})-(\\d{1,2})-(\\d{1,2})")


def _token_month(tok: str) -> tuple[int, int] | None:
    t = tok.strip()
    if not t:
        return None
    m = _MON_YEAR.match(t)
    if m and m.group(1).lower() in _MONTH_WORD:
        return (int(m.group(2)), _MONTH_WORD[m.group(1).lower()])
    m = _MDY.match(t)
    if m:
        return (int(m.group(3)), int(m.group(1)))
    m = _ISO_DATE.match(t)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return None


def _twelve_consecutive(window: list[tuple[int, int] | None]) -> bool:
    if any((w is None for w in window)):
        return False
    for a, b in zip(window, window[1:]):
        expect = (a[0] + 1, 1) if a[1] == 12 else (a[0], a[1] + 1)
        if b != expect:
            return False
    return True


def _find_month_header_window(text: str) -> list[tuple[int, int]] | None:
    for line in text.split("\n"):
        tokens = line.split("\t") if "\t" in line else re.split("\\s{2,}", line.strip())
        months = [_token_month(t) for t in tokens]
        n = len(months)
        for start in range(0, n - _MONTHS + 1):
            window = months[start : start + _MONTHS]
            if _twelve_consecutive(window):
                return window
    return None


def detect_period_month_labels(text: str) -> list[str] | None:
    window = _find_month_header_window(text)
    if window is None:
        if os.environ.get("LLM_PROVIDER") == "local":
            for line in text.splitlines():
                columns = line.split("\t")
                if columns[:2] == ["Account", "Description"] and len(columns) == 15:
                    labels = columns[2:14]
                    if labels[0] in MONTH_LABELS:
                        i = MONTH_LABELS.index(labels[0])
                        if labels == MONTH_LABELS[i:] + MONTH_LABELS[:i]:
                            return labels
        return None
    return [MONTH_LABELS[w[1] - 1] for w in window]


def detect_period_start(text: str) -> str | None:
    window = _find_month_header_window(text)
    if window is None:
        return None
    year, month = window[0]
    return f"{year:04d}-{month:02d}-01"


_CODE_SEG_SPLIT = re.compile("[.\\-]")


def _near_nines_suffix(code) -> bool:
    if not code:
        return False
    seg = _CODE_SEG_SPLIT.split(str(code).strip())[-1]
    if not seg.isdigit():
        return False
    stripped = seg.lstrip("0")
    if len(stripped) < 2:
        return False
    return int(stripped) >= 10 ** len(stripped) - 3


_NOI_LABEL = re.compile("^(?:PROPERTY\\s+)?NET\\s+OPERATING\\s+INCOME\\b")


def _rollup_label(name) -> bool:
    n = " ".join(str(name).upper().split())
    return n.startswith("TOTAL ") or n.startswith("NET ") or bool(_NOI_LABEL.match(n))


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _modal(values: list[int]) -> int | None:
    if not values:
        return None
    counts: dict[int, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return min(counts, key=lambda v: (-counts[v], v))


_NUMERIC_TOKEN = re.compile("^(?:-?[\\d,]+(?:\\.\\d+)?|\\([\\d,]+(?:\\.\\d+)?\\))$")
_PLACEHOLDERS = {"-", "–", "—", "n/a", "na", "nil", "none", "."}
_STRIP_CHARS = str.maketrans("", "", "$€£¥\xa0\u202f ")
_ACCOUNT_CODE = re.compile("^\\d+(?:[.\\-]\\d+)*$")
_ACCOUNT_CODE_AND_DESC = re.compile("^(\\d+(?:[.\\-]\\d+)+)\\s+-\\s+(.+)$")
_FULL_RUN = 13
_MONTHS = 12
REASON_PHRASES: dict[str, str] = {
    "too_few_columns": "fewer than 13 columns",
    "numeric_run_too_short": "fewer than 12 monthly figures",
    "ambiguous_total_column": "12 figures, last one looks like a total",
    "no_identifiable_name_or_code": "no line item name and no GL code",
}


def parse_numeric(s: str) -> float:
    try:
        return float(str(s).replace(",", "").replace("(", "-").replace(")", "").strip() or 0)
    except Exception:
        return 0.0


def _tokenize(line: str) -> tuple[list[str], bool]:
    if "\t" in line:
        return (line.split("\t"), False)
    tokens = re.split("\\s{2,}", line.strip())
    if len(tokens) >= _FULL_RUN:
        return (tokens, False)
    return (re.split("\\s+", line.strip()), True)


def _as_figure(tok: str) -> str | None:
    t = tok.strip().translate(_STRIP_CHARS).replace("−", "-").strip()
    if not t:
        return None
    if t.lower() in _PLACEHOLDERS:
        return "0"
    if t.endswith("-") and len(t) > 1:
        t = "-" + t[:-1]
    return t if _NUMERIC_TOKEN.match(t) else None


def _split_numeric_run(tokens: list[str]) -> tuple[list[str], list[str]]:
    end = len(tokens)
    while end > 0 and (not tokens[end - 1].strip()):
        end -= 1
    start = end
    while start > 0:
        raw = tokens[start - 1].strip()
        if not raw or _as_figure(raw) is not None:
            start -= 1
            continue
        break
    while end - start > _FULL_RUN and (not tokens[start].strip()):
        start += 1
    meta = [t.strip() for t in tokens[:start] if t.strip()]
    run = ["0" if not t.strip() else _as_figure(t) or "0" for t in tokens[start:end]]
    return (meta, run)


def _looks_like_a_total(vals: list[float]) -> bool:
    head, last = (vals[:-1], vals[-1])
    if not head or last == 0:
        return False
    body = sum(head)
    if abs(body - last) <= max(0.02, abs(last) * 1e-06):
        return True
    biggest = max((abs(v) for v in head))
    return abs(last) > biggest * 4 and abs(last) > abs(body) * 0.7


def _row_depth(tokens: list[str]) -> int:
    for tok in tokens:
        t = tok.strip()
        if not t:
            continue
        if _ACCOUNT_CODE.match(t):
            continue
        return len(tok) - len(tok.lstrip(" "))
    return 0


def _carries_a_figure(tokens: list[str]) -> bool:
    return any((_as_figure(t) is not None for t in tokens if t.strip()))


def _parse_row(
    line: str, month_labels: list[str] = MONTH_LABELS, *, prepared: bool = False
) -> tuple[dict | None, str | None]:
    tokens, loose = _tokenize(line)
    has_figure = _carries_a_figure(tokens)
    if len(tokens) < _FULL_RUN:
        return (None, "too_few_columns" if has_figure else None)
    explicit = (
        prepared and len(tokens) == 15 and all((_as_figure(t) is not None for t in tokens[2:]))
    )
    if explicit:
        meta = [tokens[1].strip()]
        numeric = [_as_figure(t) for t in tokens[2:]]
    else:
        meta, numeric = _split_numeric_run(tokens)
    if len(numeric) < _MONTHS:
        return (None, "numeric_run_too_short" if has_figure else None)
    vals = [parse_numeric(v) for v in numeric[:_MONTHS]]
    total = parse_numeric(numeric[_MONTHS]) if len(numeric) > _MONTHS else sum(vals)
    if len(numeric) == _MONTHS and _looks_like_a_total(vals):
        return (None, "ambiguous_total_column")
    code = tokens[0].strip() or None if explicit else None
    name_parts: list[str] = []
    for idx, tok in enumerate(meta):
        eligible = idx == 0 if loose else True
        combined = _ACCOUNT_CODE_AND_DESC.match(tok) if code is None and eligible else None
        if code is None and eligible and _ACCOUNT_CODE.match(tok):
            code = tok
        elif code is None and eligible and combined:
            code = combined.group(1)
            name_parts.append(combined.group(2).strip())
        else:
            name_parts.append(tok)
    name = " ".join(name_parts).strip()
    if not name:
        name = code or ""
    if not name:
        return (None, "no_identifiable_name_or_code" if has_figure else None)
    return (
        {
            "name": name,
            "account_code": code,
            "monthly_values": {month_labels[j]: vals[j] for j in range(_MONTHS)},
            "trailing_total": total,
            "_depth": _row_depth(tokens[1:] if explicit else tokens),
        },
        None,
    )


def _extract_t12_rows(
    text: str, row_map: list[int | None] | None = None
) -> tuple[list[dict], list[dict]]:
    month_labels = detect_period_month_labels(text) or MONTH_LABELS
    lines = text.split("\n")
    records: list[dict] = []
    prepared = False
    for idx, line in enumerate(lines):
        if os.environ.get("LLM_PROVIDER") == "local" and line.startswith("Account\tDescription\t"):
            prepared = True
        row, reject_reason = _parse_row(line, month_labels, prepared=prepared)
        if row is None:
            if reject_reason is not None:
                records.append(
                    {"kind": "reject", "reason": reject_reason, "line": line, "idx": idx}
                )
            else:
                tokens, _loose = _tokenize(line)
                if any((t.strip() for t in tokens)):
                    records.append({"kind": "caption", "idx": idx})
            continue
        if row["account_code"] is None and all((v == 0 for v in row["monthly_values"].values())):
            continue
        records.append({"kind": "item", "row": row, "idx": idx})
    items = [r for r in records if r["kind"] == "item"]
    has_codes = any((r["row"]["account_code"] is not None for r in items))
    suffix_convention = any((_near_nines_suffix(r["row"]["account_code"]) for r in items))
    for r in items:
        row = r["row"]
        code = row["account_code"]
        nom: set[str] = set()
        if code is not None and _near_nines_suffix(code):
            nom.add("suffix")
        if _rollup_label(row["name"]):
            nom.add("label")
        if has_codes and code is None and (not nom):
            nom.add("uncoded")
        r["nom"] = nom
        if not nom:
            r["res"] = "detail"
        elif "label" in nom and (code is None or not suffix_convention):
            r["res"] = "subtotal"
        else:
            r["res"] = "cand"
    detail_totals: list[float] = []
    detail_depths: list[int] = []
    prefix: list[float] = [0.0]
    span_starts: list[int] = [0]
    confirmed_values: list[float] = []
    direction_samples: list[int] = []

    def _mark_boundary() -> None:
        if span_starts[-1] != len(detail_totals):
            span_starts.append(len(detail_totals))

    for r in records:
        if r["kind"] == "caption":
            _mark_boundary()
            continue
        if r["kind"] == "reject":
            continue
        row = r["row"]
        if r["res"] == "detail":
            detail_totals.append(row["trailing_total"])
            detail_depths.append(row["_depth"])
            prefix.append(prefix[-1] + row["trailing_total"])
            continue
        v = row["trailing_total"]
        end = len(detail_totals)
        last = span_starts[-1]
        contiguous = end - last >= 2 and abs(prefix[end] - prefix[last] - v) <= 0.01
        if contiguous:
            block_depth = _modal(detail_depths[last:end])
            s = _sign(row["_depth"] - block_depth) if block_depth is not None else 0
            if s:
                direction_samples.append(s)
        span_confirmed = contiguous or any(
            (end - j >= 2 and abs(prefix[end] - prefix[j] - v) <= 0.01 for j in span_starts)
        )
        labelled = "label" in r["nom"]
        derived_confirmed = labelled and (
            any((abs(v - c) <= 0.01 for c in confirmed_values))
            or any(
                (
                    abs(a - b - v) <= 0.01
                    for a in confirmed_values
                    for b in confirmed_values
                    if a is not b
                )
            )
        )
        if r["res"] == "subtotal" or span_confirmed or derived_confirmed:
            r["res"] = "subtotal"
            confirmed_values.append(v)
            _mark_boundary()
        elif labelled and end - last < 2:
            r["res"] = "subtotal"
            confirmed_values.append(v)
            _mark_boundary()
        else:
            r["pending"] = "uncoded" if "uncoded" in r["nom"] else "weak" if labelled else "suffix"
            r["res"] = "pending"
    pos = direction_samples.count(1)
    neg = direction_samples.count(-1)
    direction = 1 if pos > neg else -1 if neg > pos else None
    detail_modal = _modal(
        [r["row"]["_depth"] for r in records if r["kind"] == "item" and r["res"] == "detail"]
    )
    for r in records:
        if r["kind"] != "item" or r["res"] != "pending":
            continue
        s = _sign(r["row"]["_depth"] - detail_modal) if detail_modal is not None else 0
        if direction is not None and s == direction:
            r["res"] = "subtotal"
        else:
            r["res"] = "detail"
            if r["pending"] == "uncoded":
                r["unresolved"] = True
    clean: list[dict] = []
    rejects: list[dict] = []
    order = 0
    for r in records:
        idx = r["idx"]
        if row_map is not None:
            source_row = row_map[idx] if idx < len(row_map) else None
            source_row_kind = "sheet row"
        else:
            source_row = idx + 1
            source_row_kind = "text line"
        if r["kind"] == "reject":
            rejects.append(
                {
                    "parse_error": r["reason"],
                    "raw_line": r["line"],
                    "original_order": order,
                    "source_row": source_row,
                    "source_row_kind": source_row_kind,
                }
            )
            order += 1
            continue
        if r["kind"] != "item" or r["res"] != "detail":
            continue
        row = r["row"]
        row.pop("_depth", None)
        if r.get("unresolved"):
            row["_unresolved_subtotal"] = True
            row["_source_row"] = source_row
            row["_source_row_kind"] = source_row_kind
        row["original_order"] = order
        clean.append(row)
        order += 1
    return (clean, rejects)


def extract_t12_line_items(text: str, source_format: str = None) -> list[dict]:
    clean, _rejects = _extract_t12_rows(text)
    return clean


def extract_t12_line_items_with_rejects(
    text: str, source_format: str = None, row_map: list[int | None] | None = None
) -> tuple[list[dict], list[dict]]:
    return _extract_t12_rows(text, row_map=row_map)


def _reject_label_and_amount(raw_line: str) -> tuple[str, float]:
    tokens, _loose = _tokenize(raw_line)
    non_empty = [t.strip() for t in tokens if t.strip()]
    figures = [(t, _as_figure(t)) for t in non_empty]
    amounts = [parse_numeric(fig) for _tok, fig in figures if fig is not None]
    label = " ".join((tok for tok, fig in figures if fig is None)).strip()
    amount = max(amounts, key=abs) if amounts else 0.0
    return (label, amount)


def render_reject_summary(rejects: list[dict]) -> str:
    if not rejects:
        return ""
    lines: list[str] = []
    total = 0.0
    for r in rejects:
        label, amount = _reject_label_and_amount(r.get("raw_line", ""))
        total += amount
        phrase = REASON_PHRASES.get(r.get("parse_error"), "could not be parsed")
        kind = r.get("source_row_kind") or "text line"
        row_no = r.get("source_row")
        anchor = f"row {row_no} ({kind})" if row_no is not None else f"an unlocatable row ({kind})"
        label_part = f"'{label}'" if label else "(no label or GL code)"
        lines.append(f"{anchor}, {label_part}, ${amount:,.2f} - {phrase}")
    total = round(total, 2)
    count = len(rejects)
    noun = "row" if count == 1 else "rows"
    headline = f"{count} {noun} excluded, totalling ${total:,.2f}:"
    return headline + "\n" + "\n".join(lines)


def render_unresolved_subtotal_summary(unresolved: list[dict]) -> str:
    if not unresolved:
        return ""
    reason = "carries no GL code, matches no adjacent detail-block sum, and the sheet's indentation gives no direction; kept in the totals pending review"
    lines: list[str] = []
    total = 0.0
    for item in unresolved:
        name = (item.get("name") or "").strip()
        amount = round(float(item.get("trailing_total") or 0), 2)
        total += amount
        kind = item.get("_source_row_kind") or "text line"
        row_no = item.get("_source_row")
        anchor = f"row {row_no} ({kind})" if row_no is not None else f"an unlocatable row ({kind})"
        label_part = f"'{name}'" if name else "(no label)"
        lines.append(f"{anchor}, {label_part}, ${amount:,.2f} - {reason}")
    total = round(total, 2)
    count = len(unresolved)
    noun = "row" if count == 1 else "rows"
    headline = f"{count} {noun} could not be classified as line-item detail or as a subtotal and {('was' if count == 1 else 'were')} KEPT in the totals, totalling ${total:,.2f} — review and reclassify or subtract as needed:"
    return headline + "\n" + "\n".join(lines)


def render_degraded_classification_summary(degraded: list[dict]) -> str:
    if not degraded:
        return ""
    lines: list[str] = []
    total = 0.0
    for item in degraded:
        name = (item.get("name") or "").strip()
        amount = round(float(item.get("trailing_total") or 0), 2)
        total += amount
        code = (item.get("account_code") or "").strip()
        if code:
            anchor = f"GL {code}"
        else:
            order = item.get("original_order")
            anchor = (
                f"item {order + 1} (extraction order)"
                if order is not None
                else "an unlocatable item"
            )
        label_part = f"'{name}'" if name else "(no label or GL code)"
        lines.append(
            f"{anchor}, {label_part}, ${amount:,.2f} - classification failed, labelled MiscExp at 0.3"
        )
    total = round(total, 2)
    count = len(degraded)
    noun = "line item" if count == 1 else "line items"
    headline = f"Claude classification failed for {count} {noun}; they were assigned MiscExp at low confidence (0.3) as a fallback and need manual review before being trusted. {count} rows affected, totalling ${total:,.2f}:"
    return headline + "\n" + "\n".join(lines)
