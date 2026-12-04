import pytest

from matplanerare import create_app
from matplanerare.config import TestConfig
from matplanerare.extensions import db


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    c = app.test_client()
    c.get("/")
    return c


@pytest.fixture
def other_client(app):
    c = app.test_client()
    c.get("/")
    return c


def make_plan(client, **kwargs):
    resp = client.post("/api/plans", json={"name": "Testplan", **kwargs})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def generate(client, plan_id, **kwargs):
    resp = client.post("/api/generate-list", json={"plan_id": plan_id, **kwargs})
    assert resp.status_code == 202, resp.get_json()
    job = client.get(resp.get_json()["status_url"]).get_json()
    return job
