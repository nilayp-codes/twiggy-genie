"""Map the words people use for allergens onto the dataset's vocabulary.

Guardrails will reuse `normalise_allergens` so a profile and a dish tag are
always compared in the same words.
"""

import logging

log = logging.getLogger(__name__)

# The seven tags that appear in dishes.json.
KNOWN_ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

# Keys are lowercase with spaces/hyphens turned into "_".
_ALIASES: dict[str, list[str]] = {
    "peanuts": ["peanut"],
    "groundnut": ["peanut"],
    "groundnuts": ["peanut"],
    "nut": ["peanut", "tree_nut"],  # ambiguous: "nuts" means both (DATASET_NOTES)
    "nuts": ["peanut", "tree_nut"],
    "tree_nuts": ["tree_nut"],
    "treenut": ["tree_nut"],
    "treenuts": ["tree_nut"],
    "prawn": ["shellfish"],
    "prawns": ["shellfish"],
    "shrimp": ["shellfish"],
    "crab": ["shellfish"],
    "milk": ["dairy"],
    "lactose": ["dairy"],
    "wheat": ["gluten"],
    "eggs": ["egg"],
    "soya": ["soy"],
}


def normalise_allergens(raw: list[str]) -> list[str]:
    """Lowercase, map aliases, drop duplicates (order kept). Unknown words are kept."""
    out: list[str] = []
    for item in raw:
        key = item.strip().lower().replace(" ", "_").replace("-", "_")
        if not key:
            continue
        mapped = _ALIASES.get(key, [key])
        if mapped == [key] and key not in KNOWN_ALLERGENS:
            log.warning("unknown allergen %r stored as given", key)
        for tag in mapped:
            if tag not in out:
                out.append(tag)
    return out
