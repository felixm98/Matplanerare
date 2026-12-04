# Matplaneraren

Svensk webbapp som skapar en måltidsplan och en inköpslista utifrån näringsmål, allergier, budget och vald butik. Listan prissätts med riktiga butikspriser där det går (Willys och Hemköp, per butik) och med uppskattade priser annars.

## Kom igång lokalt

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env          # fyll i ANTHROPIC_API_KEY för AI-läget
flask --app wsgi db upgrade   # skapar databasen (SQLite lokalt)
python app.py                 # http://localhost:5001
```

Utan API-nyckel fungerar appen ändå: då används den regelbaserade planeraren med 19 recept.

Tester och lint:

```bash
python -m pytest
ruff check . && ruff format --check .
```

## Struktur

```
matplanerare/
  __init__.py          create_app(), felhantering, CLI (flask cleanup)
  config.py            all konfiguration via miljövariabler
  models.py            SQLAlchemy-modeller
  schemas.py           validering av indata (pydantic)
  security.py          anonym session, ägarskapskontroller, säkerhetsheaders
  blueprints/          pages (HTML) och api (/api/…)
  services/
    planner/           ai.py (Claude), rules.py (reserv), pipeline.py (hela flödet)
    stores/            axfood.py (Willys/Hemköp live), catalog.py (offline-katalog)
    allergens.py       allergenigenkänning från ingrediensförteckningar
    units.py           förpackningsstorlekar och receptmängder → gram
    shopping.py        alternativ, ersättningar och export
    jobs.py            bakgrundsjobb med status som klienten pollar
  data/                catalog.json, recipes.json
migrations/            Alembic
tests/
```

## AI

AI-läget använder Claude via Anthropics officiella SDK med strukturerad utdata (svaret följer ett JSON-schema, så ingen egen JSON-tolkning behövs). Det görs två anrop:

1. **Planering:** recept för hela perioden och en summerad inköpslista i gram, med näringsvärden per 100 g. Standard är `claude-opus-5-5` med `effort=medium`. Planeringen kräver att kalorimål, allergier, budget och återanvändning av ingredienser vägs ihop, och här gör en stark modell märkbar skillnad.
2. **Produktval:** väljer bästa vara bland riktiga sökträffar från butiken (pris, jämförpris, förpackning, allergener). Körs med `effort=low` eftersom uppgiften är enkel.

Allt går att ändra med miljövariabler:

| Variabel | Standard | Kommentar |
|---|---|---|
| `ANTHROPIC_MODEL` | `claude-opus-5-5` | `claude-sonnet-5-5` är billigare och räcker ofta; `claude-haiku-5-5` är billigast |
| `ANTHROPIC_EFFORT` | `medium` | `low` är snabbare och billigare, `high` ger noggrannare planer |
| `ANTHROPIC_MATCH_EFFORT` | `low` | för produktvalet |
| `AI_RATE_LIMIT` | `10 per hour` | per användare |
| `AI_ENABLED` | `true` | `false` tvingar regelbaserat läge |

Om AI-anropet misslyckas faller appen tillbaka till den regelbaserade planeraren, och användaren får en varning om det.

## Priser, bilder och näringsvärden från butiker

Det här undersöktes:

| Källa | Status | Vad vi får |
|---|---|---|
| **Willys** | ✅ Används | Sök-JSON med pris, jämförpris, kampanjer och bild. Produktsida med näringsvärden, ingredienser och EAN. Butikslista (261 butiker). |
| **Hemköp** | ✅ Används | Samma plattform som Willys (Axfood). Priserna skiljer sig mellan butiker och hämtas för den butik användaren valt (206 butiker). |
| **ICA** | ❌ | Blockeras av CloudFront (403) för automatiserade anrop. |
| **Coop** | ⏸️ | Har ett officiellt API som kräver en egen prenumerationsnyckel från Coops utvecklarportal. Vi har inte lånat en nyckel från webbplatsen. |
| **Matspar.se** | ❌ Används inte | Prisjämförelsesajt. Att skrapa den bryter rimligen mot deras villkor. |
| **Livsmedelsverket** | 💡 Möjligt | Öppet API med näringsvärden för cirka 2 600 livsmedel. Det kan ersätta AI:ns uppskattade näringsvärden för varor som saknar data. |

Butiker utan livepriser (ICA, Coop, Lidl, City Gross) använder `data/catalog.json` med uppskattade priser. I gränssnittet visas priserna som **Live** eller **Uppskattat**.

**Att tänka på före kommersiell drift:**
- Axfoods JSON-gränssnitt är inte ett dokumenterat publikt API. Det kan ändras utan förvarning, och villkoren bör stämmas av med Axfood. Svaren cachas i 6 timmar, antalet samtidiga anrop är begränsat och appen identifierar sig med en ärlig User-Agent. Om något går fel används katalogen i stället.
- Produktbilderna länkas direkt från `assets.axfood.se` och är upphovsrättsskyddade. Vi laddar inte ner eller lagrar dem.
- Livepriser stängs av med `LIVE_PRICES_ENABLED=false`.

## Driftsättning (Render)

Varje push till `main` driftsätts automatiskt om tjänsten är kopplad till repot. `render.yaml` använder gratisplanen. Databasmigreringar körs automatiskt när appen startar, så inget separat release-steg behövs.

- `ANTHROPIC_API_KEY`: sätt den i Render-panelen för att slå på AI-läget.
- `SECRET_KEY`: genereras av Blueprinten. Saknas den, skapar appen en egen nyckel och sparar den på disken.
- `DATABASE_URL`: utan den används SQLite på tjänstens disk, och gratisplanens disk töms vid varje omstart och deploy. Skapa en Postgres-databas i Render och sätt `DATABASE_URL` om listorna ska sparas.

Gamla anonyma sessioner rensas med `flask --app wsgi cleanup --days 365`.

## Säkerhet

- Varje besökare får ett slumpat id i en signerad session-cookie. Listor, planer, varor och jobb som tillhör någon annan ger 404.
- CSRF-skydd på alla anrop som ändrar data. Rate limiting på AI-anrop.
- All indata valideras med pydantic. HTML escapas i klienten och CSV-export skyddas mot formelinjektion.
- Appen startar inte i produktion utan `SECRET_KEY`.
