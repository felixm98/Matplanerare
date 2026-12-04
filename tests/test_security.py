from conftest import generate, make_plan

from matplanerare import create_app
from matplanerare.config import TestConfig
from matplanerare.extensions import db


def _list_with_item(client):
    plan = make_plan(client)
    job = generate(client, plan["id"], days=1, store="ICA")
    assert job["status"] == "done", job
    result = job["result"]
    return result["id"], result["items"][0]["id"], plan["id"]


def test_other_session_cannot_touch_data(client, other_client):
    list_id, item_id, plan_id = _list_with_item(client)
    forbidden = [
        ("get", f"/api/shopping-lists/{list_id}"),
        ("put", f"/api/shopping-lists/{list_id}"),
        ("delete", f"/api/shopping-lists/{list_id}"),
        ("post", f"/api/shopping-lists/{list_id}/items"),
        ("get", f"/api/shopping-lists/{list_id}/export/csv"),
        ("get", f"/api/shopping-lists/{list_id}/export/text"),
        ("get", f"/api/shopping-lists/{list_id}/export/store/ICA"),
        ("post", f"/api/shopping-lists/{list_id}/regenerate-recipes"),
        ("put", f"/api/shopping-items/{item_id}"),
        ("delete", f"/api/shopping-items/{item_id}"),
        ("get", f"/api/shopping-items/{item_id}/alternatives"),
        ("post", f"/api/shopping-items/{item_id}/substitute"),
        ("post", f"/api/shopping-items/{item_id}/revert"),
        ("post", f"/api/shopping-items/{item_id}/substitute-combined"),
        ("get", f"/api/plans/{plan_id}"),
        ("delete", f"/api/plans/{plan_id}"),
        ("get", f"/shopping-list/{list_id}/view"),
        ("get", f"/shopping-list/{list_id}/meals"),
    ]
    for method, url in forbidden:
        resp = getattr(other_client, method)(url, json={})
        assert resp.status_code == 404, (method, url, resp.status_code)
    # generering mot någon annans plan
    resp = other_client.post("/api/generate-list", json={"plan_id": plan_id})
    assert resp.status_code == 404
    # ägaren kommer fortfarande åt allt
    assert client.get(f"/api/shopping-lists/{list_id}").status_code == 200


def test_job_status_is_private(client, other_client):
    plan = make_plan(client)
    resp = client.post("/api/generate-list", json={"plan_id": plan["id"], "days": 1})
    url = resp.get_json()["status_url"]
    assert client.get(url).status_code == 200
    assert other_client.get(url).status_code == 404


def test_csrf_required_when_enabled():
    class CsrfConfig(TestConfig):
        WTF_CSRF_ENABLED = True

    app = create_app(CsrfConfig)
    with app.app_context():
        db.create_all()
        c = app.test_client()
        html = c.get("/plan").get_data(as_text=True)
        assert 'name="csrf-token"' in html
        assert c.post("/api/plans", json={"name": "x"}).status_code == 400
        token = html.split('name="csrf-token" content="')[1].split('"')[0]
        assert c.post("/api/plans", json={"name": "x"}, headers={"X-CSRFToken": token}).status_code == 201


def test_secret_key_generated_and_shared_without_env(monkeypatch, tmp_path):
    class Prod(TestConfig):
        TESTING = False
        SECRET_KEY = None

    Prod.SQLALCHEMY_DATABASE_URI = "sqlite://"
    Prod.AUTO_MIGRATE = False
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    first = create_app(Prod, instance_path=str(tmp_path))
    second = create_app(Prod, instance_path=str(tmp_path))
    # Ingen hårdkodad nyckel – en slumpad nyckel sparas och delas mellan workers
    assert first.config["SECRET_KEY"] and len(first.config["SECRET_KEY"]) == 64
    assert first.config["SECRET_KEY"] == second.config["SECRET_KEY"]


def test_security_headers(client):
    resp = client.get("/")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_api_errors_are_json_without_internals(client):
    resp = client.get("/api/shopping-lists/999")
    assert resp.status_code == 404
    assert resp.get_json() == {"error": "Hittades inte."}
