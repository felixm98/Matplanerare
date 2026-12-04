"""Lokal utveckling: `python app.py` (debug-läge, http://localhost:5001).

Kör `flask --app wsgi db upgrade` första gången för att skapa databasen.
"""

import os

if __name__ == "__main__":
    os.environ.setdefault("FLASK_DEBUG", "1")

from matplanerare import create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    app.run(port=5001)
