"""WSGI-ingång: gunicorn wsgi:app"""

from matplanerare import create_app

app = create_app()
