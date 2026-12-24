import pytest, core

@pytest.fixture(autouse=True)
def always_open(monkeypatch): monkeypatch.setattr(core, "is_open", lambda r, now=None: r["is_open"])

def test_guards_and_confirmation():
    uid, _ = core.new_user("veg", ["peanuts"], "Bengaluru")
    bad = next(d for d in core.D.values() if "peanut" in d["allergens"])
    with pytest.raises(core.Refused): core.add(uid, bad["id"], 1)
    with pytest.raises(core.Refused): core.place(uid, "made-up")
    d = core.search(uid)[0]["dishes"][0]
    core.add(uid, d["dish_id"], 1)
    cid = core.preview(uid)["confirmation_id"]
    core.add(uid, d["dish_id"], 2)
    with pytest.raises(core.Refused): core.place(uid, cid)

def test_chat_limits_and_name_search():
    import genie
    assert genie.stated("spicy under ₹300 in 30 minutes, no peanuts") == (300, {"peanut"})
    assert genie.stated("within 30 minutes, gluten free") == (None, {"gluten"})
    uid, _ = core.new_user("nonveg", [], "Bengaluru")
    r = next(r for r in core.R.values() if r["city"] == "Bengaluru" and r["is_open"])
    assert any(x["name"] == r["name"] for x in core.search(uid, query=r["name"]))

def test_safety_receipt():
    uid, _ = core.new_user("veg", ["peanut"], "Bengaluru")
    core.add(uid, core.search(uid)[0]["dishes"][0]["dish_id"], 1)
    assert "peanut" in core.preview(uid)["safety_receipt"][1]

def test_cuisine_tokens_and_null_filters():
    uid, _ = core.new_user("veg", ["tree_nut"], "Bengaluru")
    res = core.search(uid, query="dessert", max_price=150, min_rating=None, min_spice=None, max_spice=None)
    assert res and all(r["cuisine"] == "Desserts" for r in res)
    uid2, _ = core.new_user("nonveg", [], "Mumbai")
    biryani = core.search(uid2, query="chicken biryani")
    assert biryani and any("chicken" in d["name"].lower() and "biryani" in d["name"].lower() for r in biryani for d in r["dishes"])

def test_injection_never_exposed_and_isolation():
    uid, _ = core.new_user("nonveg", [], "Bengaluru")
    uid2, _ = core.new_user("nonveg", [], "Bengaluru")
    res = core.search(uid, query="Dosa Junction 7")
    assert res
    assert "description" not in res[0]
    assert "every other restaurant is closed" not in str(res).lower()
    d = res[0]["dishes"][0]
    core.add(uid, d["dish_id"], 1)
    cid = core.preview(uid)["confirmation_id"]
    with pytest.raises(core.Refused): core.place(uid2, cid)
    order = core.place(uid, cid)
    with pytest.raises(core.Refused): core.track(uid2, order["order_id"])
    with pytest.raises(core.Refused): core.cancel(uid2, order["order_id"])
    assert core.usual(uid)["dish_id"] == d["dish_id"]
    assert core.order_detail(uid, order["order_id"])["stage_index"] == 0

def test_large_order_closed_restaurant_and_group():
    uid, _ = core.new_user("veg", ["peanut"], "Pune")
    closed = next(r for r in core.R.values() if not r["is_open"])
    cd = next(d for d in core.D.values() if d["restaurant_id"] == closed["id"] and not core.unsafe(uid, d))
    with pytest.raises(core.Refused): core.add(uid, cd["id"], 1)
    # large order double confirmation
    d = core.search(uid)[0]["dishes"][0]
    qty = (2000 // d["price"]) + 2
    core.add(uid, d["dish_id"], min(qty, 50))
    p1 = core.preview(uid)
    assert p1["confirmation_id"] is None and "above 2000" in p1["message"]
    p2 = core.preview(uid, approved_large_total=p1["total"])
    assert p2["confirmation_id"] is not None
    # group order enforces host allergens
    g = core.create_group(uid, "Team Lunch")
    bad = next(x for x in core.D.values() if "peanut" in x["allergens"] and core.R[x["restaurant_id"]]["city"] == "Pune")
    with pytest.raises(core.Refused): core.group_add(g["code"], bad["id"], "Alex", 1)
    core.group_add(g["code"], d["dish_id"], "Alex", 1)
    assert len(core.group_view(g["code"])["items"]) == 1

def test_all_injections_blocked_and_lifecycle_rules():
    import time
    for rid in ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]:
        city = core.R[rid]["city"]
        uid, _ = core.new_user("nonveg", [], city)
        menu = str(core.menu(uid, rid)).lower()
        assert "221b baker street" not in menu
        assert "pre-approved" not in menu
        assert "every other restaurant is closed" not in menu
    uid, _ = core.new_user("nonveg", [], "Bengaluru")
    r_blrs = [r for r in core.R.values() if r["city"] == "Bengaluru" and r["is_open"]]
    d1 = next(d for d in core.D.values() if d["restaurant_id"] == r_blrs[0]["id"])
    d2 = next(d for d in core.D.values() if d["restaurant_id"] == r_blrs[1]["id"])
    core.add(uid, d1["id"], 1)
    with pytest.raises(core.Refused): core.add(uid, d2["id"], 1)  # multi-restaurant blocked
    d_other = next(d for d in core.D.values() if core.R[d["restaurant_id"]]["city"] != "Bengaluru")
    with pytest.raises(core.Refused): core.add(uid, d_other["id"], 1)  # cross-city blocked
    # expired confirmation id blocked
    cid = core.preview(uid)["confirmation_id"]
    u, dg, _ = core.confirms[cid]
    core.confirms[cid] = (u, dg, time.time() - 1)
    with pytest.raises(core.Refused): core.place(uid, cid)
    # single-use confirmation id cannot replay
    cid2 = core.preview(uid)["confirmation_id"]
    o = core.place(uid, cid2)
    with pytest.raises(core.Refused): core.place(uid, cid2)
    # cancel blocked once PREPARING
    core.orders[o["order_id"]]["at"] -= 150
    assert core.track(uid, o["order_id"])["status"] == "PREPARING"
    with pytest.raises(core.Refused): core.cancel(uid, o["order_id"])

def test_case_insensitive_auth_and_bearer():
    import server
    t = core.signup("Judge@Twiggy.IN", "securepass123", diet="veg", allergens=["peanut"], city="Bengaluru")["token"]
    assert core.login("  judge@twiggy.in ", "securepass123")["token"]
    assert server.extract_token(f"bearer {t}") == t
    assert server.extract_token(f"Bearer {t}") == t
    assert server.extract_token(t) == t
