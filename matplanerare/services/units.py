"""Enhetskonvertering för förpackningsstorlekar och receptmängder."""

from __future__ import annotations

import re

_NUM = r"(\d+(?:[.,]\d+)?)"
_UNIT_GRAMS = {"kg": 1000.0, "hg": 100.0, "g": 1.0, "l": 1000.0, "dl": 100.0, "cl": 10.0, "ml": 1.0}
# Ungefärlig vikt per styck för vanliga råvaror (gram)
PIECE_GRAMS = {
    "ägg": 60,
    "lök": 100,
    "rödlök": 100,
    "vitlök": 5,
    "vitlöksklyfta": 5,
    "klyfta": 5,
    "paprika": 150,
    "tomat": 100,
    "gurka": 350,
    "morot": 70,
    "banan": 120,
    "äpple": 150,
    "apelsin": 180,
    "citron": 100,
    "lime": 60,
    "avokado": 170,
    "potatis": 90,
    "zucchini": 250,
    "aubergine": 300,
    "broccoli": 400,
    "blomkål": 600,
    "tortilla": 40,
    "bröd": 40,
    "skiva": 30,
}
# Volym -> gram för torra varor och kryddor där densiteten skiljer sig från vatten
DENSITY = {"mjöl": 0.6, "socker": 0.85, "ris": 0.85, "havregryn": 0.4, "salt": 1.2, "olja": 0.92}
SPOON_ML = {"msk": 15.0, "tsk": 5.0, "krm": 1.0}


def _density(name: str) -> float:
    """Densitet om något ord i namnet slutar på en känd torrvara ("vetemjöl", men inte "mjölk")."""
    words = re.findall(r"[a-zåäö]+", name)
    return next((d for key, d in DENSITY.items() if any(w.endswith(key) for w in words)), 1.0)


def _to_float(text: str) -> float:
    return float(text.replace(",", "."))


def parse_pack_grams(weight: str | None, name: str | None = None) -> float | None:
    """Tolka förpackningsstorlek, t.ex. '1,5l', 'ca: 850g', '4x125g', '12-p'."""
    text = f"{weight or ''} {name or ''}".lower().replace("ca:", "").replace("ca ", "")
    multi = re.search(rf"(\d+)\s*[x×]\s*{_NUM}\s*(kg|hg|g|l|dl|cl|ml)\b", text)
    if multi:
        return int(multi.group(1)) * _to_float(multi.group(2)) * _UNIT_GRAMS[multi.group(3)]
    single = re.search(rf"{_NUM}\s*(kg|hg|g|l|dl|cl|ml)\b", text)
    if single:
        return _to_float(single.group(1)) * _UNIT_GRAMS[single.group(2)]
    pieces = re.search(r"(\d+)\s*(?:-?\s*p(?:ack)?|st)\b", text)
    if pieces:
        count = int(pieces.group(1))
        per_piece = next((g for key, g in PIECE_GRAMS.items() if key in text), 60)
        return count * per_piece
    return None


def amount_to_grams(amount: float | None, unit: str | None, name: str = "") -> float | None:
    """Omvandla en receptmängd (400 g, 2 dl, 3 st, 1 msk) till gram."""
    if amount is None:
        return None
    unit = (unit or "").strip().lower().rstrip(".")
    name = (name or "").lower()
    if unit in _UNIT_GRAMS:
        grams = amount * _UNIT_GRAMS[unit]
        if unit in {"l", "dl", "cl", "ml"}:
            grams *= _density(name)
        return grams
    if unit in SPOON_ML:
        return amount * SPOON_ML[unit] * _density(name)
    if unit in {"st", "styck", "", "klyftor", "klyfta", "skivor", "skiva", "pkt", "förp"}:
        per_piece = next((g for key, g in PIECE_GRAMS.items() if key in name), None)
        if unit in {"klyftor", "klyfta"}:
            per_piece = 5
        if unit in {"skivor", "skiva"}:
            per_piece = 30
        if unit in {"pkt", "förp"}:
            per_piece = 400
        return amount * (per_piece or 100)
    return None
