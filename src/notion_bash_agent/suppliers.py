"""The large task's 40 made-up supplier reviews, and its expected answer.

Print the pages as JSON with `python -m notion_bash_agent.suppliers`.
"""

import json
import random

FIRST = [
    "Alder",
    "Birch",
    "Cobalt",
    "Delta",
    "Ember",
    "Fjord",
    "Granite",
    "Harbor",
    "Indigo",
    "Juniper",
]
SECOND = ["Freight", "Packaging", "Labs", "Print"]
FAILED = [
    "The latest security audit, in {month}, was failed because of {problem}.",
    "In {month} the supplier did not pass its most recent security audit: {problem}.",
]
RECOVERED = (
    "An audit in {month} 2025 was failed because of {problem}. The latest one, in {later} 2026, "
    "was passed after the fixes were checked."
)
PASSED = [
    "The latest security audit, in {month}, was passed with no major findings.",
    "In {month} the supplier passed its most recent security audit, with minor notes.",
]
PROBLEMS = ["shared admin passwords", "unpatched servers", "missing access logs", "no backup tests"]
MONTHS = ["March", "April", "May", "June"]
FILLER = [
    "Account contacts reply within one working day, and the quarterly review meetings took place.",
    "Invoices matched the orders, apart from two small corrections that were settled quickly.",
    "The delivery team moved to a new site this year, which caused a short dip in on-time orders.",
    "Staff who use the service rated it well, but asked for clearer notice of planned downtime.",
    "The support portal was replaced in the spring. Older tickets can still be found by reference.",
    "Prices were held for the year. The supplier expects a modest rise at the next renewal.",
    "Two other firms were compared. Neither offered enough of a saving to justify a switch.",
    "Training material was updated and shared with the regional teams ahead of the summer.",
]


def make_pages() -> tuple[list[dict[str, str]], dict[str, int], list[str]]:
    """Return the pages, the failed suppliers' contract values and the recovered suppliers."""
    pick = random.Random(7)
    names = [f"{first} {second}" for second in SECOND for first in FIRST]
    pick.shuffle(names)
    kinds = ["failed"] * 6 + ["recovered"] * 6 + ["passed"] * 28
    pick.shuffle(kinds)
    pages, failed, recovered = [], {}, []
    for name, kind in zip(names, kinds, strict=True):
        value = pick.randrange(12_000, 95_000, 500)
        facts = {"month": pick.choice(MONTHS), "problem": pick.choice(PROBLEMS), "later": "August"}
        if kind == "failed":
            audit, failed[name] = pick.choice(FAILED), value
        elif kind == "recovered":
            audit = RECOVERED
            recovered.append(name)
        else:
            audit = pick.choice(PASSED)
        filler = pick.sample(FILLER, 6)
        text = [
            f"This is a made-up review of {name} for the 2026 supplier round. "
            + " ".join(filler[:2]),
            f"The contract is worth ${value:,} a year and renews in {pick.choice(MONTHS)} 2027. "
            + filler[2],
            f"{filler[3]} {audit.format(**facts)} {filler[4]}",
            filler[5],
        ]
        pages.append({"title": f"Supplier review: {name}", "content": "\n\n".join(text)})
    return pages, failed, recovered


PAGES, FAILED_VALUES, RECOVERED_NAMES = make_pages()
TOTAL = sum(FAILED_VALUES.values())

if __name__ == "__main__":
    print(json.dumps(PAGES, indent=2))
