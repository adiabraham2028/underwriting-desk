import re


def normalize(s: str) -> str:
    return " ".join(str(s).lower().split())


_EXAMPLES = {
    "MarketRent": "Residential rent before vacancy",
    "LTL": "Contract rent variance from market",
    "Vacancy": "Rental loss on empty units",
    "Concessions": "Discounts on new leases",
    "BadDebt": "Rent balances written off",
    "RUBSInc": "Water charges recovered from tenants",
    "RetailInc": "Rent from storefront leases",
    "OtherInc": "Income from parking permits",
    "Payroll": "Onsite employee wages",
    "MgmtFee": "Monthly fee for property management",
    "Landscaping": "Garden and lawn upkeep",
    "Repairs": "Routine plumbing repairs",
    "Turnover": "Apartment cleaning between tenants",
    "Utilities": "Common area electricity charges",
    "SecurityLife": "Fire alarm monitoring service",
    "Advert": "Advertising for available apartments",
    "Admin": "Office and bookkeeping costs",
    "Insurance": "Building insurance premiums",
    "PropTax": "Annual real estate tax",
    "MiscExp": "Other operating costs",
    "CapEx": "Capital improvements to the building",
}
THE_21_CATEGORIES = list(_EXAMPLES)
SEED_NAMES = {normalize(label): category for category, label in _EXAMPLES.items()}
SEED_GL: dict[str, str] = {}
GL_CODE = re.compile("(?!)")


def gate_account_code(account_code) -> str | None:
    return None


def classify_by_gl(account_code: str) -> str | None:
    return None


def classify_by_name(line_item_name: str) -> str | None:
    return SEED_NAMES.get(normalize(line_item_name))
