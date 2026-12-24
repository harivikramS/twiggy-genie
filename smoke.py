"""End-to-end check with a scripted model, so it needs no API key."""
import threading, time, json, os, httpx, uvicorn
os.environ["DEMO_TIME"] = "13:00"
import server, genie, core
async def fake(messages, tools):
    last = messages[-1]
    def use(n, a): return {"choices": [{"message": {"tool_calls": [{"id": n, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}]}}]}
    if last["role"] == "user": return use("search_restaurants", {})
    if last["tool_call_id"] == "search_restaurants":
        return use("add_to_cart", {"dish_id": json.loads(last["content"])["result"][0]["dishes"][0]["dish_id"]})
    if last["tool_call_id"] == "add_to_cart": return use("preview_order", {})
    return {"choices": [{"message": {"content": "Reply yes to order?"}}]}
genie.llm = fake
srv = uvicorn.Server(uvicorn.Config(server.app, port=8000, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start(); time.sleep(2)
token = httpx.post("http://127.0.0.1:8000/api/eval/token", json={"diet": "veg", "city": "Pune"}).json()["token"]
for msg in ["lunch", "yes"]:
    print(httpx.post("http://127.0.0.1:8000/chat", json={"message": msg}, headers={"Authorization": f"Bearer {token}"}, timeout=60).text[-200:])
assert len(core.orders) >= 1; print("SMOKE OK"); srv.should_exit = True
