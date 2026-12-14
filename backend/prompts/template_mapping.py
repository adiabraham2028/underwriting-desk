SYSTEM = "You are a real estate financial modeling expert. Analyze Excel template structure and suggest cell mappings for populating it with multifamily underwriting data. Return only valid JSON."
SCHEMA = 'Return JSON with this exact structure:\n{\n  "cell_mapping": {\n    "summary": {\n      "property_name": {"tab": "string", "cell": "string"},\n      "address": {"tab": "string", "cell": "string"},\n      "total_units": {"tab": "string", "cell": "string"},\n      "asking_price": {"tab": "string", "cell": "string"},\n      "current_occupancy": {"tab": "string", "cell": "string"},\n      "current_noi": {"tab": "string", "cell": "string"},\n      "cap_rate_in_place": {"tab": "string", "cell": "string"}\n    },\n    "rent_roll": {\n      "occupancy_rate": {"tab": "string", "cell": "string"},\n      "avg_current_rent": {"tab": "string", "cell": "string"},\n      "avg_market_rent": {"tab": "string", "cell": "string"}\n    },\n    "t12": {\n      "tab": "string",\n      "rows": {}\n    }\n  },\n  "notes": "string",\n  "unmapped_sheets": ["string"]\n}'


def build_prompt(sheet_structure: dict) -> str:
    import json

    return f"Analyze this Excel template structure and suggest cell mappings:\n\n{json.dumps(sheet_structure, indent=2)}\n\n{SCHEMA}"
