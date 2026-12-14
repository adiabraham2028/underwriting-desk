"""Run from the source root using Python 3.12 and requirements.txt."""
import asyncio
import json
from pathlib import Path
import secrets
import sys
import tempfile

import httpx

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "backend"))
from desktop_app import build_app


async def test():
    with tempfile.TemporaryDirectory() as d:
        key = secrets.token_hex(32)
        app = build_app(Path(d), root / "ui", key, 39809)
        from services.t12_profiles import statement_profile, compatible
        from services.local_classification import classify_or_split
        from services.local_sheet import prepare_local_sheet, SheetError
        from services.excel_extractor import extract_excel_text_with_row_map
        from services.t12_extractor import detect_period_start
        header = "Line,Apr,May,Jun,Jul,Aug,Sep,Oct,Nov,Dec,Jan,Feb,Mar,Total"
        years = "," + ",".join(["2031"] * 9 + ["2032"] * 3)
        amounts = ",".join(["1"] * 12) + ",12"
        source = "\n".join(["Income", "Example property", "12 Month Statement", "", header, years,
                            "Unit revenue," + amounts, "", "Expenses", "Example property",
                            "12 Month Statement", "", header, years, "Repairs," + amounts])
        sheet = prepare_local_sheet(source.encode(), "Monthly.csv", "t12")
        text, _ = extract_excel_text_with_row_map(sheet.data)
        assert detect_period_start(text) == "2031-04-01"
        assert "Unit revenue" in text and "Repairs" in text
        for invalid in (source.replace("Example property", "Other property", 1),
                        "Line,Period to Date,Year to Date\nItem,2,2"):
            try:
                prepare_local_sheet(invalid.encode(), "Check.csv", "t12")
            except SheetError:
                pass
            else:
                raise AssertionError("Ambiguous or summary-only data accepted")
        from services.classification_memory import effective_scope
        layout = {"family": "monthly", "headers": ["Description", "<month>", "<month>"]}
        chart = [{"name": "Fictional line " + str(i), "account_code": str(i)} for i in range(6)]
        profile = statement_profile(layout, chart)
        assert compatible(profile, statement_profile(layout, chart[::-1]))
        assert not compatible(profile, statement_profile(dict(layout, headers=["Other"]), chart))
        assert not compatible(profile, statement_profile(layout, chart[:2]))
        assert effective_scope("compatible", None) == "project"

        class LimitedModel:
            def __init__(self):
                self.sizes = []

            async def complete_json_with_retry(self, _, content, **kwargs):
                rows = json.loads(content)["rows"]
                self.sizes.append(len(rows))
                if len(rows) > 2:
                    return {}
                return {key: "Admin" for key in rows}

        model = LimitedModel()
        records = [dict(r, _rule=("Admin", False), _ambiguous=False) for r in chart]
        await classify_or_split(records, [], model)
        assert all(r["category"] == "Admin" and not r.get("_llm_error_fallback") for r in records)
        assert model.sizes == [6, 3, 1, 2, 3, 1, 2]
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url="http://127.0.0.1:39809") as http:
                assert (await http.get("/api/desktop/session")).status_code == 403
                http.headers["X-DESK-Instance"] = key
                info = (await http.get("/api/desktop/session")).raise_for_status().json()
                http.headers["Authorization"] = "Bearer " + info["access_token"]
                assert (await http.get("/api/deals")).raise_for_status().json() == []
                assert (await http.get("/")).raise_for_status().text.count("id=\"root\"") == 1
                result = await http.post("/api/deals", json={"name": "Example building", "city": "Test",
                                        "state": "CA", "address": "1 Sample Lane", "zip_code": "90000",
                                        "total_units": 8})
                result.raise_for_status()
                assert len((await http.get("/api/deals")).json()) == 1
                assert (await http.get("/api/desktop/backup")).content.startswith(b"SQLite format 3")
    print("Passed profile, layout, inference retry, isolation, session, deal and backup checks.")


if __name__ == "__main__":
    asyncio.run(test())
