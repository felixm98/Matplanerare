import pytest

from matplanerare.services.allergens import detect_tags, is_allowed
from matplanerare.services.units import amount_to_grams, parse_pack_grams


@pytest.mark.parametrize(
    "weight,name,grams",
    [
        ("1,5l", "Mellanmjölk", 1500),
        ("ca: 850g", "Kycklingfilé", 850),
        ("1kg", "Ris", 1000),
        ("4x125g", "Yoghurt", 500),
        ("75cl", "Olja", 750),
        (None, "Ägg 12-pack", 720),
        ("", "Okänd", None),
    ],
)
def test_parse_pack_grams(weight, name, grams):
    assert parse_pack_grams(weight, name) == grams


def test_amount_to_grams():
    assert amount_to_grams(2, "dl", "mjölk") == 200
    assert amount_to_grams(1, "dl", "vetemjöl") == 60
    assert amount_to_grams(3, "st", "ägg") == 180
    assert amount_to_grams(1, "msk", "olivolja") == pytest.approx(13.8)
    assert amount_to_grams(1, "kg", "potatis") == 1000


@pytest.mark.parametrize(
    "name,ingredients,labels,cats,expected,absent",
    [
        ("Kycklingfilé", "Kycklingbröstfilé 87%", [], ["Kött & fågel"], {"meat", "animal"}, {"lactose"}),
        ("Mellanmjölk 1,5%", "MJÖLK, vitamin D", [], None, {"lactose", "animal"}, set()),
        ("Laktosfri Mjölk", None, [], None, {"animal"}, {"lactose", "gluten"}),
        ("Havredryck", "Vatten, HAVRE", [], None, {"gluten"}, {"lactose", "animal"}),
        ("Kokosmjölk 17%", None, [], None, set(), {"lactose", "animal"}),
        ("Lingonlimpa Glutenfri", None, ["crossed_ax"], None, set(), {"gluten"}),
        ("Nötter Mix", None, [], None, {"nuts"}, {"meat"}),
        ("Vegofärs Fryst", "SOJAPROTEIN", [], None, {"soy"}, {"meat", "animal"}),
        ("Ägg 10p", None, [], ["Mejeri, ost & ägg", "Ägg"], {"eggs", "animal"}, {"lactose"}),
        ("Blandfärs", None, [], None, {"meat"}, set()),
    ],
)
def test_detect_tags(name, ingredients, labels, cats, expected, absent):
    tags = set(detect_tags(name, ingredients, labels, cats))
    assert expected <= tags
    assert not (absent & tags)


def test_is_allowed_diets():
    assert not is_allowed(["meat", "animal"], ["vegetarian"])
    assert is_allowed(["lactose", "animal"], ["vegetarian"])
    assert not is_allowed(["lactose", "animal"], ["vegan"])
    assert is_allowed(None, ["vegan"])  # okänt = tillåtet (detaljer hämtas först i flödet)
