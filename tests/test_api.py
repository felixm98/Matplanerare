from conftest import generate, make_plan


def test_plan_validation(client):
    resp = client.post("/api/plans", json={"name": "x", "calories": "mycket"})
    assert resp.status_code == 400
    assert "calories" in resp.get_json()["error"]
    resp = client.post("/api/plans", json={"name": "x", "calories": 50})
    assert resp.status_code == 400
    plan = make_plan(client, allergies=["vegan", "påhittad"], calories=2500)
    assert plan["allergies"] == ["vegan"]
    assert plan["daily_targets"]["calories"]["value"] == 2500


def test_plan_update_keeps_other_fields(client):
    plan = make_plan(client, calories=2400, protein=120)
    resp = client.put(f"/api/plans/{plan['id']}", json={"name": "Ny"})
    data = resp.get_json()
    assert data["name"] == "Ny"
    assert data["calories"] == 2400 and data["protein"] == 120


def test_generate_validation(client):
    plan = make_plan(client)
    assert client.post("/api/generate-list", json={"plan_id": plan["id"], "days": 0}).status_code == 400
    assert client.post("/api/generate-list", json={"plan_id": plan["id"], "household_size": 99}).status_code == 400
    job = generate(
        client,
        plan["id"],
        include_breakfast=False,
        include_lunch=False,
        include_dinner=False,
        include_snacks=False,
    )
    assert job["status"] == "error"
    assert "minst en måltid" in job["error"]


def test_rule_based_generation(client):
    plan = make_plan(client, calories=2000)
    job = generate(client, plan["id"], days=3, household_size=2, store="ICA")
    assert job["status"] == "done", job
    result = job["result"]
    assert result["ai_generated"] is False
    assert len(result["recipes"]) == 9  # 3 dagar x 3 måltider
    assert result["items"], "listan ska ha varor"
    assert result["total_cost"] > 0
    for item in result["items"]:
        assert item["quantity"] >= 1
        assert item["needed_grams"] > 0
        assert item["price"]["is_live"] is False  # ICA -> uppskattat
    # recepten är skalade mot kalorimålet
    per_day = {}
    for r in result["recipes"]:
        per_day[r["day"]] = per_day.get(r["day"], 0) + r["calories_per_portion"]
    assert all(1800 <= kcal <= 2200 for kcal in per_day.values()), per_day
    assert any("uppskattade" in w for w in result["warnings"])
    # sidor renderas
    assert client.get(f"/shopping-list/{result['id']}/view").status_code == 200
    assert client.get(f"/shopping-list/{result['id']}/meals").status_code == 200


def test_vegan_generation_has_no_animal_products(client):
    plan = make_plan(client, allergies=["vegan"])
    result = generate(client, plan["id"], days=3, store="Willys")["result"]
    for item in result["items"]:
        tags = set(item["product"]["allergen_tags"])
        assert not tags & {"meat", "fish", "animal", "lactose", "eggs"}, item["product"]["name"]


def test_budget_warning(client):
    plan = make_plan(client)
    result = generate(client, plan["id"], days=7, household_size=4, budget=100, store="Coop")["result"]
    assert any("Budgeten" in w for w in result["warnings"])


def test_item_update_substitute_revert(client):
    plan = make_plan(client)
    result = generate(client, plan["id"], days=2, store="ICA")["result"]
    list_id = result["id"]
    item = next(i for i in result["items"] if i["search_term"] == "mellanmjölk")

    resp = client.put(f"/api/shopping-items/{item['id']}", json={"quantity": 3, "checked": True})
    assert resp.get_json()["quantity"] == 3 and resp.get_json()["checked"] is True
    assert client.put(f"/api/shopping-items/{item['id']}", json={"quantity": -1}).status_code == 400

    alts = client.get(f"/api/shopping-items/{item['id']}/alternatives").get_json()
    assert alts["single"]
    new_id = alts["single"][0]["id"]
    resp = client.post(f"/api/shopping-items/{item['id']}/substitute", json={"new_product_id": new_id})
    assert resp.status_code == 200
    assert resp.get_json()["item"]["product"]["id"] == new_id
    assert resp.get_json()["item"]["was_substituted"] is True
    resp = client.post(f"/api/shopping-items/{item['id']}/revert")
    assert resp.get_json()["item"]["product"]["id"] == item["product"]["id"]

    before = client.get(f"/api/shopping-lists/{list_id}").get_json()["total_cost"]
    client.delete(f"/api/shopping-items/{item['id']}")
    after = client.get(f"/api/shopping-lists/{list_id}").get_json()["total_cost"]
    assert after < before


def test_combined_substitute(client):
    plan = make_plan(client)
    result = generate(client, plan["id"], days=2, store="ICA")["result"]
    list_id, item = result["id"], result["items"][0]
    products = [i["product"]["id"] for i in result["items"][1:3]]
    resp = client.post(
        f"/api/shopping-items/{item['id']}/substitute-combined",
        json={"product_ids": products, "quantities": [1, 2]},
    )
    assert resp.status_code == 200
    data = client.get(f"/api/shopping-lists/{list_id}").get_json()
    assert len(data["items"]) == len(result["items"]) + 1


def test_exports(client):
    plan = make_plan(client)
    result = generate(client, plan["id"], days=1, store="ICA")["result"]
    lid = result["id"]
    client.post(f"/api/shopping-lists/{lid}/items", json={"product": {"name": '=HYPERLINK("x")'}})
    csv = client.get(f"/api/shopping-lists/{lid}/export/csv")
    body = csv.get_data(as_text=True)
    assert body.startswith("﻿Produkt;")
    assert "'=HYPERLINK" in body  # formelinjektion neutraliserad
    text = client.get(f"/api/shopping-lists/{lid}/export/text").get_json()
    assert "Totalt" in text["text"]
    store = client.get(f"/api/shopping-lists/{lid}/export/store/Hemköp").get_json()
    assert store["store_url"] == "https://www.hemkop.se/"
    assert client.get(f"/api/shopping-lists/{lid}/export/store/evil").status_code == 400


def test_settings_validation(client):
    assert client.put("/api/user-settings", json={"postal_code": "123"}).status_code == 400
    assert client.put("/api/user-settings", json={"preferred_store": "Okänd"}).status_code == 400
    data = client.put(
        "/api/user-settings", json={"postal_code": "41101", "preferred_store": "Hemköp", "store_id": "4269"}
    ).get_json()
    assert data["postal_code"] == "411 01" and data["store_id"] == "4269"
    # byte av kedja nollställer vald butik
    data = client.put("/api/user-settings", json={"preferred_store": "ICA"}).get_json()
    assert data["store_id"] is None


def test_search_uses_catalog_offline(client):
    results = client.get("/api/search?q=mjölk&limit=5").get_json()
    assert results and all(p["id"] for p in results)
    assert client.get("/api/search?q=").get_json() == []
