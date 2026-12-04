"""Allergen- och kostklassning av produkter.

Enligt EU-förordning 1169/2011 ska allergener framhävas i ingrediensförteckningen
(i Sverige oftast med VERSALER). Vi använder det tillsammans med produktnamn,
märkningar och kategorier för att tagga produkter.
"""

from __future__ import annotations

import re

from ..constants import FORBIDDEN_TAGS

_ALLERGEN_WORDS = {
    "gluten": ["VETE", "RÅG", "KORN", "HAVRE", "DINKEL", "SPELT", "GLUTEN", "KAMUT", "VETEMJÖL", "DURUMVETE"],
    "lactose": ["MJÖLK", "LAKTOS", "GRÄDDE", "SMÖR", "OST", "VASSLE", "MJÖLKPROTEIN", "SKUMMJÖLK"],
    "nuts": [
        "MANDEL",
        "MANDLAR",
        "HASSELNÖT",
        "VALNÖT",
        "CASHEW",
        "PEKANNÖT",
        "PISTASCH",
        "MACADAMIA",
        "PARANÖT",
        "NÖTTER",
        "JORDNÖT",
    ],
    "eggs": ["ÄGG", "ÄGGULA", "ÄGGVITA"],
    "fish": [
        "FISK",
        "LAX",
        "TORSK",
        "SILL",
        "TONFISK",
        "RÄKOR",
        "RÄKA",
        "KRÄFTDJUR",
        "BLÖTDJUR",
        "MUSSLOR",
        "ANSJOVIS",
    ],
    "soy": ["SOJA", "SOJABÖNOR", "SOJAPROTEIN"],
}

# Ord i namn/kategori som säger något om kött/fisk/animaliskt ursprung
_NAME_TAGS = {
    # Matchas från ordbörjan (eller som ändelse i sammansättningar för de längre orden)
    "meat": [
        "kött",
        "färs",
        "nötfärs",
        "nötkött",
        "fläsk",
        "kyckling",
        "kalkon",
        "bacon",
        "korv",
        "skinka",
        "lamm",
        "vilt",
        "salami",
        "kebab",
        "köttbullar",
        "högrev",
        "entrecote",
    ],
    "fish": ["lax", "torsk", "fisk", "sill", "tonfisk", "räk", "sej", "makrill", "kaviar", "skaldjur"],
    "lactose": ["mjölk", "grädde", "ost", "yoghurt", "kvarg", "smör", "crème fraiche", "keso", "kesella", "filmjölk"],
    "eggs": ["ägg"],
    "gluten": [
        "vete",
        "pasta",
        "spaghetti",
        "bröd",
        "couscous",
        "bulgur",
        "tortilla",
        "vetemjöl",
        "rågmjöl",
        "nudlar",
        "makaroner",
    ],
    "nuts": [
        "nötter",
        "nötmix",
        "mandel",
        "mandlar",
        "cashew",
        "hasselnöt",
        "valnöt",
        "jordnöt",
        "pistage",
        "pekannöt",
    ],
}
_PLANT_PROTEIN = ["soja", "vego", "quorn", "växtbaserad", "bönfärs", "linsfärs", "tofu", "oumph", "vegetarisk"]
_VEGAN_HINTS = ["vegansk", "vegan", "växtbaserad", "havredryck", "sojadryck", "oatly", "tofu", "quorn vegan"]
_NOT_ANIMAL_CATEGORIES = ["frukt", "grönsak", "skafferi", "bröd", "dryck"]
_ANIMAL_CATEGORIES = ["kött", "fågel", "chark", "fisk", "skaldjur", "mejeri", "ost", "ägg"]


def detect_tags(
    name: str | None,
    ingredients: str | None = None,
    labels: list[str] | None = None,
    categories: list[str] | None = None,
) -> list[str]:
    name_l = (name or "").lower()
    cats_l = " ".join(categories or []).lower()
    labels = labels or []
    tags: set[str] = set()

    if ingredients:
        # Versaler i ingrediensförteckningen = allergener
        upper_words = set(re.findall(r"\b[A-ZÅÄÖ]{3,}\b", ingredients))
        for tag, words in _ALLERGEN_WORDS.items():
            if any(w in upper_words or any(u.startswith(w) for u in upper_words) for w in words):
                tags.add(tag)

    for tag, words in _NAME_TAGS.items():
        # Ordbörjan ("korvbröd") eller sammansättningens sista led ("blandfärs", "prästost")
        if any(re.search(rf"(?<![a-zåäö]){re.escape(w)}|{re.escape(w)}(?![a-zåäö])", name_l) for w in words):
            tags.add(tag)
    if any(w in name_l for w in _PLANT_PROTEIN):
        tags.discard("meat")

    if any(c in cats_l for c in ["kött", "fågel", "chark"]):
        tags.add("meat")
    if any(c in cats_l for c in ["fisk", "skaldjur"]):
        tags.add("fish")
    # Mejerikategorin innehåller även ägg – titta bara på den mest specifika kategorin
    last_cat = (categories or [""])[-1].lower()
    if any(w in last_cat for w in ["mjölk", "ost", "yoghurt", "grädde", "smör", "fil", "kvarg", "keso"]):
        tags.add("lactose")

    is_vegan = any(h in name_l for h in _VEGAN_HINTS)
    plant_drink = any(
        d in name_l
        for d in [
            "havredryck",
            "sojadryck",
            "mandeldryck",
            "risdryck",
            "kokosmjölk",
            "kokosgrädde",
            "havregrädde",
            "havrefraiche",
        ]
    )
    animal_source = tags & {"meat", "fish", "lactose", "eggs"} or (
        any(c in cats_l for c in _ANIMAL_CATEGORIES) and not any(c in cats_l for c in _NOT_ANIMAL_CATEGORIES)
    )
    if animal_source and not (is_vegan or plant_drink):
        tags.add("animal")

    # Undantag/överstyrningar
    if "laktosfri" in name_l or plant_drink:
        tags.discard("lactose")
    if "glutenfri" in name_l or "crossed_ax" in labels:
        tags.discard("gluten")
    if is_vegan:
        tags -= {"meat", "fish", "lactose", "eggs", "animal"}
    return sorted(tags)


def forbidden_tags(allergies: list[str] | None) -> set[str]:
    out: set[str] = set()
    for allergy in allergies or []:
        out |= FORBIDDEN_TAGS.get(allergy, set())
    return out


def is_allowed(tags: list[str] | None, allergies: list[str] | None) -> bool:
    """False om produkten har en förbjuden tagg. Okända taggar (None) räknas som tillåtna
    men ska helst kontrolleras genom att hämta produktdetaljer först."""
    if not tags:
        return True
    return not (set(tags) & forbidden_tags(allergies))
