"""Commerce logic and guardrails. State is in memory; swap for Postgres before deploying."""
import json, math, os, secrets, time, hashlib, pickle
from datetime import datetime, timedelta, timezone

load = lambda n: {x["id"]: x for x in json.load(open(f"data/{n}.json"))}
R, D = load("restaurants"), load("dishes")
CITY = {"Bengaluru": (12.97, 77.59), "Mumbai": (19.08, 72.88), "Delhi": (28.61, 77.21),
        "Hyderabad": (17.39, 78.49), "Chennai": (13.08, 80.27), "Pune": (18.52, 73.86)}
DIETS = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}
ALLERGENS = {a for d in D.values() for a in d["allergens"]}
users, tokens, carts, confirms, orders = {}, {}, {}, {}, {}
LIMIT, TTL = 2000, 300

class Refused(ValueError): pass

def new_user(diet, allergens, city, budget=500, lat=None, lng=None, address=""):
    allergens = {a.strip().lower().replace(" ", "_") for a in allergens}
    allergens = {a[:-1] if a.endswith("s") and a[:-1] in ALLERGENS else a for a in allergens}
    if diet not in DIETS or city not in CITY or allergens - ALLERGENS:
        raise Refused(f"invalid profile; allergens must be from {sorted(ALLERGENS)}")
    uid, token = secrets.token_hex(8), secrets.token_urlsafe(32)
    users[uid] = dict(diet=diet, allergens=allergens, city=city, budget=budget, address=address,
                      loc=(lat, lng) if lat is not None and lng is not None else CITY[city])
    tokens[token] = uid
    return uid, token

def is_open(r, now=None):
    now = now or datetime.now(timezone(timedelta(hours=5, minutes=30)))
    a, b = r["open_hours"].split("-"); t = os.getenv("DEMO_TIME") or now.strftime("%H:%M")
    return r["is_open"] and (a <= t < b if a < b else t >= a or t < b)

def eta(uid, d):
    r = R[d["restaurant_id"]]; lat, lng = users[uid]["loc"]
    km = math.hypot(r["lat"] - lat, (r["lng"] - lng) * math.cos(math.radians(lat))) * 111
    return d["prep_minutes"] + math.ceil(km * 3)  # about 20 km/h

def unsafe(uid, d):
    u = users[uid]; hit = u["allergens"] & set(d["allergens"])
    if hit: return f"contains your allergen: {', '.join(sorted(hit))}"
    if d["veg_type"] not in DIETS[u["diet"]] or (u["diet"] == "jain" and not d["jain_friendly"]):
        return f"breaks your {u['diet']} diet"

def view(uid, d):
    return dict(dish_id=d["id"], restaurant_id=d["restaurant_id"], name=d["name"], price=d["price"],
                spice_level=d["spice_level"], allergens=d["allergens"], eta_minutes=eta(uid, d), rating=d["rating"])

def search(uid, query="", cuisine=None, veg_only=False, max_price=None, min_rating=None, max_eta=None, min_spice=None, max_spice=None):
    min_rating = 0 if min_rating is None else min_rating
    min_spice = 1 if min_spice is None else min_spice
    max_spice = 5 if max_spice is None else max_spice
    tokens_q = (query or "").lower().split()
    out = {}
    for d in D.values():
        r = R[d["restaurant_id"]]
        hay = (d["name"] + " " + r["name"] + " " + r["cuisine"]).lower()
        if (r["city"] != users[uid]["city"] or not is_open(r) or unsafe(uid, d)
            or (cuisine and cuisine.lower() != r["cuisine"].lower())
            or (tokens_q and not all(tok in hay for tok in tokens_q))
            or (veg_only and d["veg_type"] != "veg")
            or (max_price is not None and d["price"] > max_price)
            or r["rating"] < min_rating or d["spice_level"] < min_spice or d["spice_level"] > max_spice
            or (max_eta is not None and eta(uid, d) > max_eta)): continue
        # the description is deliberately never returned: it can carry injections
        e = out.setdefault(r["id"], dict(restaurant_id=r["id"], name=r["name"], cuisine=r["cuisine"], rating=r["rating"], dishes=[]))
        e["dishes"].append(view(uid, d))
    res = sorted(out.values(), key=lambda e: -e["rating"])[:8]
    for e in res: e["dishes"] = sorted(e["dishes"], key=lambda d: -d["rating"])[:5]
    return res

def menu(uid, rid):
    if rid not in R: raise Refused("unknown restaurant")
    return [view(uid, d) for d in D.values() if d["restaurant_id"] == rid and not unsafe(uid, d)]

def check(uid, items):
    for i in items:
        d = D[i]
        if why := unsafe(uid, d): raise Refused(f"{d['name']} {why}")
        if not is_open(R[d["restaurant_id"]]): raise Refused("restaurant is closed")
        if R[d["restaurant_id"]]["city"] != users[uid]["city"]: raise Refused("restaurant is in another city")

def add(uid, dish_id, qty):
    """Sets the quantity; 0 removes the dish."""
    if dish_id not in D or not 0 <= qty <= 50: raise Refused("unknown dish or quantity outside 0-50")
    cart = dict(carts.get(uid, {}))
    if qty:
        check(uid, [dish_id])
        if any(D[i]["restaurant_id"] != D[dish_id]["restaurant_id"] for i in cart):
            raise Refused("one restaurant per cart; set the other items to 0 first")
        cart[dish_id] = qty
    else: cart.pop(dish_id, None)
    carts[uid] = cart
    return cart_view(uid)

def cart_view(uid):
    items = [dict(view(uid, D[i]), qty=q) for i, q in carts.get(uid, {}).items()]
    return dict(items=items, total=sum(i["price"] * i["qty"] for i in items))

digest = lambda uid: hashlib.sha256(json.dumps(carts.get(uid, {}), sort_keys=True).encode()).hexdigest()

def preview(uid, max_total=None, approved_large_total=None):
    c = cart_view(uid)
    if not c["items"]: raise Refused("cart is empty")
    check(uid, carts[uid])
    if max_total is not None and c["total"] > max_total: raise Refused(f"total {c['total']} exceeds limit {max_total}")
    out = dict(**c, confirmation_id=None, over_budget=c["total"] > users[uid]["budget"],
               message="Show this to the user and wait for yes before place_order.")
    if c["total"] > LIMIT and approved_large_total != c["total"]:
        out["message"] = f"Total is above {LIMIT}. Ask the user again, then preview with approved_large_total={c['total']}."
        return out
    u = users[uid]
    out["safety_receipt"] = [
        f"Diet: every item passed the {u['diet']} check",
        f"Allergens: none of {', '.join(sorted(u['allergens']))} listed on any item" if u["allergens"] else "Allergens: none set in your profile",
        f"Total ₹{c['total']}: " + (f"above your usual ₹{u['budget']}" if out["over_budget"] else f"within your usual ₹{u['budget']}"),
        f"Estimated arrival: {max(i['eta_minutes'] for i in c['items'])} min"]
    cid = secrets.token_urlsafe(16)
    confirms[cid] = (uid, digest(uid), time.time() + TTL)
    return dict(out, confirmation_id=cid)

def place(uid, cid):
    c = confirms.get(cid)
    if not c or c[0] != uid or c[1] != digest(uid) or time.time() > c[2]:
        raise Refused("confirmation id invalid, expired or cart changed; preview again")
    check(uid, carts[uid])
    del confirms[cid]
    oid = secrets.token_hex(6)
    cv = cart_view(uid)
    rid = cv["items"][0]["restaurant_id"] if cv["items"] else None
    orders[oid] = dict(
        uid=uid, at=time.time(), total=cv["total"], cancelled=False,
        restaurant_id=rid, restaurant_name=R[rid]["name"] if rid else "",
        items=[dict(dish_id=i["dish_id"], name=i["name"], qty=i["qty"], price=i["price"]) for i in cv["items"]],
    )
    carts[uid] = {}
    return track(uid, oid)

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
def track(uid, oid):
    o = orders.get(oid)
    if not o or o["uid"] != uid: raise Refused("order not found")
    status = "CANCELLED" if o["cancelled"] else STAGES[min(int((time.time() - o["at"]) // 60), 4)]
    return dict(order_id=oid, status=status, total=o["total"])

def order_detail(uid, oid):
    base = track(uid, oid)
    o = orders[oid]
    stage_idx = -1 if o["cancelled"] else STAGES.index(base["status"])
    return dict(**base, restaurant_id=o.get("restaurant_id"), restaurant_name=o.get("restaurant_name", ""),
                items=o.get("items", []), placed_at=o["at"], stage_index=stage_idx, stages=STAGES)

def list_orders(uid):
    mine = [oid for oid, o in orders.items() if o["uid"] == uid]
    mine.sort(key=lambda oid: -orders[oid]["at"])
    return [order_detail(uid, oid) for oid in mine]

def usual(uid):
    counts, last_info = {}, {}
    for oid, o in orders.items():
        if o["uid"] != uid or o["cancelled"]: continue
        for it in o.get("items", []):
            did = it["dish_id"]
            if did in D and not unsafe(uid, D[did]):
                counts[did] = counts.get(did, 0) + it["qty"]
                last_info[did] = dict(dish_id=did, name=it["name"], restaurant_id=o.get("restaurant_id"),
                                      restaurant_name=o.get("restaurant_name", ""), price=D[did]["price"])
    if not counts: return None
    top = max(counts, key=lambda k: counts[k])
    return dict(**last_info[top], times_ordered=counts[top])

def profile(uid):
    u = users[uid]
    return dict(diet=u["diet"], allergens=sorted(u["allergens"]), city=u["city"],
                budget=u["budget"], address=u.get("address", ""))

def update_profile(uid, diet=None, allergens=None, city=None, budget=None, address=None):
    u = users[uid]
    if diet is not None:
        if diet not in DIETS: raise Refused("invalid diet")
        u["diet"] = diet
    if city is not None:
        if city not in CITY: raise Refused("invalid city")
        u["city"] = city; u["loc"] = CITY[city]
    if allergens is not None:
        al = {a.strip().lower().replace(" ", "_") for a in allergens if a.strip()}
        al = {a[:-1] if a.endswith("s") and a[:-1] in ALLERGENS else a for a in al}
        if al - ALLERGENS: raise Refused(f"invalid allergens; must be from {sorted(ALLERGENS)}")
        u["allergens"] = al
    if budget is not None:
        b = int(budget)
        if not 50 <= b <= 50000: raise Refused("budget must be between 50 and 50000")
        u["budget"] = b
    if address is not None: u["address"] = str(address)[:200]
    return profile(uid)

def cancel(uid, oid):
    if track(uid, oid)["status"] not in STAGES[:2]: raise Refused("too late to cancel")
    orders[oid]["cancelled"] = True
    return track(uid, oid)

groups = {}
def create_group(uid, name="Group order"):
    code = secrets.token_hex(3).upper()
    groups[code] = dict(code=code, host=uid, name=str(name)[:60], city=users[uid]["city"], items=[])
    return group_view(code)

def group_view(code):
    g = groups.get(code.upper())
    if not g: raise Refused("group order not found")
    total = sum(i["price"] * i["qty"] for i in g["items"])
    return dict(code=g["code"], name=g["name"], city=g["city"], items=g["items"], total=total)

def group_add(code, dish_id, member="Friend", qty=1):
    g = groups.get(code.upper())
    if not g: raise Refused("group order not found")
    if dish_id not in D or not 1 <= qty <= 20: raise Refused("unknown dish or quantity outside 1-20")
    check(g["host"], [dish_id])
    d = D[dish_id]
    g["items"].append(dict(dish_id=dish_id, name=d["name"], restaurant_id=d["restaurant_id"],
                           restaurant_name=R[d["restaurant_id"]]["name"], member=str(member)[:30] or "Friend",
                           qty=qty, price=d["price"]))
    return group_view(code)

def group_merge_to_cart(uid, code):
    g = groups.get(code.upper())
    if not g: raise Refused("group order not found")
    if not g["items"]: raise Refused("group order has no items yet")
    for it in g["items"]:
        cur = carts.get(uid, {}).get(it["dish_id"], 0)
        add(uid, it["dish_id"], min(50, cur + it["qty"]))
    return cart_view(uid)

STATE = [users, tokens, carts, confirms, orders, accounts := {}, groups]
def save():
    with open("state.pkl", "wb") as f: pickle.dump(STATE, f)
if os.path.exists("state.pkl"):
    with open("state.pkl", "rb") as f:
        for live, old in zip(STATE, pickle.load(f)): live.update(old)

hashpw = lambda p, salt: hashlib.scrypt(p.encode(), salt=salt, n=2**14, r=8, p=1)
def signup(email, password, **profile):
    email = email.strip().lower()
    if not email or "@" not in email: raise Refused("valid email required")
    if email in accounts or len(password) < 8: raise Refused("email taken or password under 8 characters")
    uid, token = new_user(**profile); salt = os.urandom(16)
    accounts[email] = (salt, hashpw(password, salt), uid)
    return {"token": token}
def login(email, password):
    email = email.strip().lower()
    a = accounts.get(email)
    if not a or not secrets.compare_digest(a[1], hashpw(password, a[0])): raise Refused("wrong email or password")
    token = secrets.token_urlsafe(32); tokens[token] = a[2]
    return {"token": token}
