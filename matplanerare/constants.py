"""Konstanter: allergener, rekommenderat dagligt intag (RDI) och butiker.

RDI-värdena är generella riktlinjer för friska vuxna (Livsmedelsverket/NNR) och
inte medicinska råd. Individuella behov varierar med ålder, kön, aktivitet m.m.
"""

# Fördefinierade allergener/intoleranser
ALLERGENS = {
    "gluten": {"name": "Gluten", "description": "Vete, råg, korn, havre", "icon": "🌾"},
    "lactose": {"name": "Laktos", "description": "Mjölkprodukter", "icon": "🥛"},
    "nuts": {"name": "Nötter", "description": "Alla typer av nötter och mandlar", "icon": "🥜"},
    "eggs": {"name": "Ägg", "description": "Ägg och äggprodukter", "icon": "🥚"},
    "fish": {"name": "Fisk & skaldjur", "description": "Fisk, räkor, musslor etc.", "icon": "🐟"},
    "soy": {"name": "Soja", "description": "Sojabönor och sojaprodukter", "icon": "🫘"},
    "vegetarian": {"name": "Vegetarisk", "description": "Utesluter kött och fisk", "icon": "🥬"},
    "vegan": {"name": "Vegansk", "description": "Utesluter alla animaliska produkter", "icon": "🌱"},
}

# RDI (Recommended Daily Intake) - Svenska rekommendationer
RDI_VALUES = {
    "calories": {
        "value": 2000,
        "unit": "kcal",
        "name": "Kalorier",
        "description": "Dagligt energibehov för måttligt aktiv vuxen",
    },
    "protein": {"value": 60, "unit": "g", "name": "Protein", "description": "Ca 0.8-1.0 g per kg kroppsvikt"},
    "carbs": {"value": 280, "unit": "g", "name": "Kolhydrater", "description": "45-60% av dagligt energiintag"},
    "fat": {"value": 70, "unit": "g", "name": "Fett", "description": "25-35% av dagligt energiintag"},
    "fiber": {"value": 30, "unit": "g", "name": "Fiber", "description": "Viktigt för tarmhälsa"},
    "sugar": {"value": 50, "unit": "g", "name": "Socker", "description": "Max 10% av energiintag"},
    "salt": {"value": 6, "unit": "g", "name": "Salt", "description": "WHO rekommenderar max 5g"},
    "vitamin_a": {"value": 800, "unit": "µg", "name": "Vitamin A", "description": "Syn, immunförsvar, hud"},
    "vitamin_c": {"value": 80, "unit": "mg", "name": "Vitamin C", "description": "Antioxidant, immunförsvar"},
    "vitamin_d": {
        "value": 15,
        "unit": "µg",
        "name": "Vitamin D",
        "description": "Ben, immunförsvar - extra viktigt i Norden",
    },
    "vitamin_e": {"value": 10, "unit": "mg", "name": "Vitamin E", "description": "Antioxidant, cellskydd"},
    "vitamin_b12": {"value": 2.5, "unit": "µg", "name": "Vitamin B12", "description": "Nervsystem, blodbildning"},
    "calcium": {"value": 900, "unit": "mg", "name": "Kalcium", "description": "Ben och tänder"},
    "iron": {"value": 12, "unit": "mg", "name": "Järn", "description": "Blodbildning - högre behov för kvinnor"},
    "magnesium": {"value": 320, "unit": "mg", "name": "Magnesium", "description": "Muskler, nerver, energi"},
    "potassium": {"value": 3500, "unit": "mg", "name": "Kalium", "description": "Blodtryck, muskelfunktion"},
    "zinc": {"value": 8, "unit": "mg", "name": "Zink", "description": "Immunförsvar, sårläkning"},
}

# Butikskedjor som kan väljas. Willys och Hemköp (Axfood) har livepriser.
STORES = ["Willys", "Hemköp", "ICA", "Coop", "Lidl", "City Gross"]
LIVE_PRICE_CHAINS = ["Willys", "Hemköp"]

# Andel av dagens energi per måltid (normaliseras efter valda måltider)
MEAL_SHARES = {"frukost": 0.20, "lunch": 0.35, "middag": 0.35, "mellanmål": 0.10}

# Allergi-/kostval -> produkt-taggar som inte får förekomma
FORBIDDEN_TAGS = {
    "gluten": {"gluten"},
    "lactose": {"lactose"},
    "nuts": {"nuts"},
    "eggs": {"eggs"},
    "fish": {"fish"},
    "soy": {"soy"},
    "vegetarian": {"meat", "fish"},
    "vegan": {"meat", "fish", "animal", "lactose", "eggs"},
}

NUTRIENT_KEYS = ["calories", "protein", "carbs", "fat", "fiber"]
