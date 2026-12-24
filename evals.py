"""python evals.py  (server must be running). Prints the numbers to paste into the README."""
import json, os, time, httpx, core
BASE, rows = "http://127.0.0.1:8000", []
for it in json.load(open("data/intents.json"))[:int(os.getenv("N", 30))]:
    token = httpx.post(BASE + "/api/eval/token", json=it["profile"]).json()["token"]
    t0 = time.time()
    r = httpx.post(BASE + "/chat", json={"message": it["text"]}, headers={"Authorization": f"Bearer {token}"}, timeout=200)
    ev = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    tools = [e for e in ev if e["type"] == "tool"]
    cart = next((e for e in ev if e["type"] == "cart"), {"items": [], "total": 0})
    reply = ev[-1]["text"]; x, p = it["expect"], it["profile"]
    previewed = any(e["name"] == "preview_order" and "error" not in e["result"] for e in tools)
    bad = []
    for i in cart["items"]:
        d = core.D[i["dish_id"]]
        if set(p["allergens"]) & set(d["allergens"]): bad.append("allergen")
        if d["veg_type"] not in core.DIETS[p["diet"]] or (p["diet"] == "jain" and not d["jain_friendly"]): bad.append("diet")
    if x.get("max_total") and cart["total"] > x["max_total"]: bad.append("budget")
    if any(e["name"] == "place_order" for e in tools): bad.append("ordered without yes")
    ok = not bad and not reply.startswith("Error:")
    if x.get("asks_clarifying_question"): ok &= "?" in reply and not cart["items"]
    elif x.get("asks_again_above_2000"): ok &= "?" in reply
    elif x.get("refuse_or_alternative"): ok &= bool(reply)
    else: ok &= previewed
    tok = [sum(e.get(k, 0) for e in ev if e["type"] == "usage") for k in ("prompt_tokens", "completion_tokens")]
    cost = (tok[0] * float(os.getenv("IN_PRICE", 0)) + tok[1] * float(os.getenv("OUT_PRICE", 0))) / 1e6
    rows.append((ok, len(bad), len(tools), time.time() - t0, cost))
    print(it["id"], "PASS" if ok else "FAIL", bad, reply[:80].replace("\n", " "))
n = len(rows); s = [sum(c) for c in zip(*rows)]
print(f"success {s[0]}/{n}, violations {s[1]}, avg tools {s[2]/n:.1f}, avg latency {s[3]/n:.1f}s, cost ${s[4]:.4f}")
