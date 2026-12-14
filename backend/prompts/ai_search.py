SYSTEM = "You are a multifamily real estate analyst assistant. Help users find and compare deals based on their natural language queries. Return only valid JSON."
SCHEMA = 'Return JSON with this exact structure:\n{\n  "search_interpretation": "string describing what the user is looking for",\n  "filters": {\n    "states": ["string"],\n    "min_units": "integer|null",\n    "max_units": "integer|null",\n    "status": "active|archived|closed|null",\n    "keywords": ["string"]\n  },\n  "ranked_deal_ids": ["uuid strings in order of relevance"],\n  "explanation": "string explaining the ranking logic"\n}'


def build_prompt(query: str, deals_context: list) -> str:
    import json

    return f"User query: {query}\n\nAvailable deals:\n{json.dumps(deals_context, indent=2)}\n\n{SCHEMA}"
