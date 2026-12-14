SYSTEM = "You are a multifamily real estate analyst performing data quality analysis. You will be given extracted data from multiple documents for the same property. Identify conflicts, inconsistencies, and provide reconciliation recommendations. Return only valid JSON."
SCHEMA = 'Return JSON with this exact structure:\n{\n  "conflicts": [\n    {\n      "field": "string",\n      "severity": "critical|warning|info",\n      "description": "string",\n      "source_a_label": "string",\n      "source_a_value": "string",\n      "source_b_label": "string",\n      "source_b_value": "string",\n      "recommended_value": "string|null",\n      "recommendation_rationale": "string"\n    }\n  ],\n  "reconciliation_notes": "string",\n  "recommended_values": {\n    "total_units": "value|null",\n    "occupancy_rate": "value|null",\n    "current_noi": "value|null",\n    "asking_price": "value|null"\n  },\n  "overall_data_quality": "high|medium|low",\n  "data_quality_notes": "string"\n}'


def build_prompt(rent_roll_data: dict, t12_data: dict, om_data: dict) -> str:
    import json

    content = f"Analyze conflicts between these three data sources for the same property:\n\nRENT ROLL EXTRACTION:\n{json.dumps(rent_roll_data, indent=2)}\n\nT-12 OPERATING STATEMENT EXTRACTION:\n{json.dumps(t12_data, indent=2)}\n\nOFFERING MEMORANDUM EXTRACTION:\n{json.dumps(om_data, indent=2)}\n\n{SCHEMA}"
    return content
