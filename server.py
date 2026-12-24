from typing import Any
from pydantic import BaseModel
from mcp.server.fastmcp import FastMCP, Context
from starlette.responses import JSONResponse
import core

class Dish(BaseModel):
    dish_id: str; restaurant_id: str; name: str; price: int; spice_level: int
    allergens: list[str]; eta_minutes: int; rating: float
class Item(Dish): qty: int
class Restaurant(BaseModel):
    restaurant_id: str; name: str; cuisine: str; rating: float; dishes: list[Dish]
class Cart(BaseModel): items: list[Item]; total: int
class Preview(Cart): confirmation_id: str | None; over_budget: bool; message: str; safety_receipt: list[str] = []
class Order(BaseModel): order_id: str; status: str; total: int

mcp = FastMCP("twiggy", host="0.0.0.0", stateless_http=True)

def extract_token(header: str) -> str:
    h = (header or "").strip()
    if h.lower().startswith("bearer "): return h[7:].strip()
    return h

def who(ctx: Context) -> str:
    t = extract_token(ctx.request_context.request.headers.get("authorization", ""))
    uid = core.tokens.get(t)
    if not uid: raise core.Refused("unauthorized")
    return uid

@mcp.tool()
def search_restaurants(ctx: Context, query: str = "", cuisine: str | None = None, veg_only: bool = False,
                       max_price: int | None = None, min_rating: float | None = None, max_eta: int | None = None,
                       min_spice: int | None = None, max_spice: int | None = None) -> list[Restaurant]:
    """Search open restaurants. query matches dish, restaurant, or cuisine names. Do not put diet/allergen words in query; results are already safe for the user's diet and allergens. Spice is 1-5."""
    return core.search(who(ctx), query, cuisine, veg_only, max_price, min_rating, max_eta, min_spice, max_spice)
@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[Dish]:
    """Menu, without dishes unsafe for this user."""
    return core.menu(who(ctx), restaurant_id)
@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set a dish's quantity (0 removes it)."""
    return core.add(who(ctx), dish_id, quantity)
@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Current cart."""
    return core.cart_view(who(ctx))
@mcp.tool()
def preview_order(ctx: Context, max_total: int | None = None, approved_large_total: int | None = None) -> Preview:
    """Preview and get a confirmation id. Pass any spending limit the user stated as max_total."""
    return core.preview(who(ctx), max_total, approved_large_total)
@mcp.tool()
def place_order(ctx: Context, confirmation_id: str) -> Order:
    """Only call after the user has said yes to the preview."""
    return core.place(who(ctx), confirmation_id)
@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Order status."""
    return core.track(who(ctx), order_id)
@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel before preparation starts."""
    return core.cancel(who(ctx), order_id)

@mcp.custom_route("/api/eval/token", methods=["POST"])
async def eval_token(req):
    try:
        p = await req.json()
        _, token = core.new_user(p["diet"], p.get("allergens", []), p["city"], p.get("budget", 500))
    except Exception as e:
        return JSONResponse({"error": str(e)}, 400)
    core.save()
    return JSONResponse({"token": token})


def error_page(code: int, title: str, message: str) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{code} — Twiggy Genie</title>
<style>
body{{margin:0;min-height:100dvh;display:grid;place-items:center;padding:20px;font-family:'Plus Jakarta Sans',system-ui,sans-serif;background:#FAF5ED;color:#1E1612}}
.card{{max-width:460px;width:100%;background:#FFFDF9;border:1px solid #E6DCD0;border-radius:24px;padding:34px;text-align:center;box-shadow:0 18px 50px rgba(30,22,18,.08)}}
.code{{font-family:Georgia,serif;font-size:64px;font-weight:700;color:#D94B1E;line-height:1}}
h1{{font-size:22px;margin:12px 0 8px}}
p{{color:#5C4F47;font-size:14.5px;line-height:1.55;margin:0 0 22px}}
.actions{{display:flex;gap:10px;justify-content:center;flex-wrap:wrap}}
a{{text-decoration:none;padding:10px 18px;border-radius:12px;font-weight:700;font-size:14px}}
.primary{{background:linear-gradient(135deg,#F06A28,#D94B1E);color:#fff}}
.ghost{{border:1px solid #D4C6B4;color:#5C4F47;background:#fff}}
</style></head><body><div class="card"><div class="code">{code}</div><h1>{title}</h1><p>{message}</p>
<div class="actions"><a class="primary" href="/">Back to Twiggy Genie</a><a class="ghost" href="/health">Check status</a></div>
</div></body></html>""",
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )

async def app(scope, receive, send):
    """401 for /mcp without a valid bearer token; branded 404/500 pages for browser routes."""
    if scope["type"] != "http":
        return await inner(scope, receive, send)
    path = scope.get("path", "")
    is_api = path.startswith("/api/") or path.startswith("/mcp") or path == "/chat" or path == "/health"
    if path.startswith("/mcp"):
        h = dict(scope["headers"]).get(b"authorization", b"").decode()
        if extract_token(h) not in core.tokens:
            return await JSONResponse({"error": "unauthorized"}, 401)(scope, receive, send)
    if is_api:
        try:
            return await inner(scope, receive, send)
        except Exception as e:
            print("api error:", type(e).__name__, e)
            return await JSONResponse({"error": "internal server error"}, 500)(scope, receive, send)

    status_box = {"code": 200}
    async def send_wrap(msg):
        if msg["type"] == "http.response.start":
            status_box["code"] = msg["status"]
            if status_box["code"] == 404:
                return
        if msg["type"] == "http.response.body" and status_box["code"] == 404:
            return
        await send(msg)
    try:
        await inner(scope, receive, send_wrap)
        if status_box["code"] == 404:
            page = error_page(404, "Page not found", "We couldn't find that route. Return to Twiggy Genie to browse safe menus or chat with the ordering assistant.")
            await page(scope, receive, send)
    except Exception as e:
        print("server error:", type(e).__name__, e)
        page = error_page(500, "Something went wrong", "Our server hit an unexpected error while handling this request. Please try again in a moment.")
        await page(scope, receive, send)

import asyncio, json, os
from datetime import datetime, timedelta, timezone
from starlette.responses import FileResponse, HTMLResponse, StreamingResponse
import pathlib
import genie

STATIC_IMG_DIR = pathlib.Path("static/images").resolve()
CUISINE_IMAGES = {
    "Biryani": "/static/images/biryani.jpg",
    "Chinese": "/static/images/chinese.jpg",
    "Desserts": "/static/images/desserts.jpg",
    "Healthy": "/static/images/healthy.jpg",
    "North Indian": "/static/images/north-indian.jpg",
    "Seafood": "/static/images/seafood.jpg",
    "South Indian": "/static/images/south-indian.jpg",
    "Street Food": "/static/images/street-food.jpg",
}

@mcp.custom_route("/static/images/{name}", methods=["GET"])
async def static_image(req):
    name = req.path_params["name"]
    if not name or "/" in name or "\\" in name or ".." in name:
        return JSONResponse({"error": "not found"}, 404)
    p = (STATIC_IMG_DIR / name).resolve()
    if p.parent != STATIC_IMG_DIR or not p.is_file():
        return JSONResponse({"error": "not found"}, 404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=86400"})

def current_hour():
    t = os.getenv("DEMO_TIME")
    if t: return int(t.split(":")[0])
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).hour

@mcp.custom_route("/api/meta", methods=["GET"])
async def meta(req):
    h = current_hour()
    meal = "breakfast" if 5 <= h < 11 else "lunch" if 11 <= h < 16 else "snack" if 16 <= h < 19 else "dinner" if 19 <= h < 23 else "late-night"
    return JSONResponse({
        "cities": sorted(core.CITY.keys()),
        "cuisines": sorted({r["cuisine"] for r in core.R.values()}),
        "allergens": sorted(core.ALLERGENS),
        "diets": list(core.DIETS.keys()),
        "counts": {"restaurants": len(core.R), "dishes": len(core.D), "open_now": sum(1 for r in core.R.values() if core.is_open(r))},
        "hour": h,
        "meal": meal,
        "demo_time": os.getenv("DEMO_TIME") or None,
        "cuisine_images": CUISINE_IMAGES,
    })

@mcp.custom_route("/api/me", methods=["GET"])
async def me(req):
    try: uid = core.tokens[bearer(req)]
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    return JSONResponse({"profile": core.profile(uid), "usual": core.usual(uid), "orders": core.list_orders(uid), "cart": core.cart_view(uid)})

@mcp.custom_route("/api/profile", methods=["POST"])
async def update_prof(req):
    try:
        uid = core.tokens[bearer(req)]
        out = core.update_profile(uid, **(await req.json()))
        core.save()
        return JSONResponse({"profile": out})
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

@mcp.custom_route("/api/orders", methods=["GET"])
async def orders_list(req):
    try: uid = core.tokens[bearer(req)]
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    return JSONResponse({"orders": core.list_orders(uid)})

@mcp.custom_route("/api/orders/{oid}/stream", methods=["GET"])
async def order_stream(req):
    t = req.query_params.get("token") or extract_token(req.headers.get("authorization", ""))
    if t not in core.tokens: return JSONResponse({"error": "unauthorized"}, 401)
    uid, oid = core.tokens[t], req.path_params["oid"]
    async def events():
        last = None
        for _ in range(320):
            try: d = core.order_detail(uid, oid)
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"
                break
            if d["status"] != last:
                last = d["status"]
                yield f"data: {json.dumps(d)}\n\n"
            if d["status"] in ("DELIVERED", "CANCELLED"): break
            await asyncio.sleep(2)
    return StreamingResponse(events(), media_type="text/event-stream")

@mcp.custom_route("/api/group", methods=["POST"])
async def group_create(req):
    try:
        uid = core.tokens[bearer(req)]
        body = await req.json()
        out = core.create_group(uid, body.get("name", "Group order"))
        core.save()
        return JSONResponse(out)
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

@mcp.custom_route("/api/group/{code}", methods=["GET"])
async def group_get(req):
    try: return JSONResponse(core.group_view(req.path_params["code"]))
    except Exception as e: return JSONResponse({"error": str(e)}, 404)

@mcp.custom_route("/api/group/{code}/add", methods=["POST"])
async def group_add_item(req):
    try:
        body = await req.json()
        out = core.group_add(req.path_params["code"], body["dish_id"], body.get("member", "Friend"), int(body.get("qty", 1)))
        core.save()
        return JSONResponse(out)
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

@mcp.custom_route("/api/group/{code}/merge", methods=["POST"])
async def group_merge(req):
    try:
        uid = core.tokens[bearer(req)]
        out = core.group_merge_to_cart(uid, req.path_params["code"])
        core.save()
        return JSONResponse(out)
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

def bearer(req):
    t = extract_token(req.headers.get("authorization", ""))
    if t not in core.tokens: raise PermissionError
    return t

@mcp.custom_route("/health", methods=["GET"])
async def health(req):
    return JSONResponse({"status": "ok", "restaurants": len(core.R), "dishes": len(core.D), "mcp": "/mcp"})

@mcp.custom_route("/api/{op}", methods=["POST"])
async def rest(req):
    op = req.path_params["op"]
    try:
        a = await req.json()
        if op in ("signup", "login"): out = getattr(core, op)(**a)
        else:
            fn = {"search": core.search, "menu": core.menu, "cart": core.add, "view_cart": core.cart_view,
                  "preview": core.preview, "place": core.place, "track": core.track, "cancel": core.cancel,
                  "order_detail": core.order_detail, "usual": core.usual}.get(op)
            if not fn: return JSONResponse({"error": "unknown endpoint"}, 404)
            out = fn(core.tokens[bearer(req)], **a)
        core.save(); return JSONResponse(out)
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

@mcp.custom_route("/chat", methods=["POST"])
async def chat(req):
    try: token = bearer(req)
    except PermissionError: return JSONResponse({"error": "unauthorized"}, 401)
    text = (await req.json())["message"]
    async def events():
        try:
            async for e in genie.chat(token, text, os.getenv("SELF_URL", "http://127.0.0.1:8000")):
                yield f"data: {json.dumps(e)}\n\n"
        except Exception as e:
            while getattr(e, "exceptions", None): e = e.exceptions[0]  # unwrap ExceptionGroup
            res = getattr(e, "response", None)
            if res is not None and res.status_code == 429:
                msg = "The AI model is temporarily rate-limited (HTTP 429). Please wait a moment and retry, or browse and order directly from the left Browse panel — all guardrails still apply."
            elif res is not None and res.status_code in (401, 403):
                msg = "The configured LLM API key was rejected. Check LLM_API_KEY, or continue ordering directly via Browse & Bill."
            elif "Timeout" in type(e).__name__:
                msg = "The AI model took too long to respond. Please retry your message."
            else:
                why = f"HTTP {res.status_code}: {res.text[:220]}" if res is not None else f"{type(e).__name__}: {e}"
                msg = "Temporary assistant error: " + why
            print("chat error:", type(e).__name__, getattr(res, "status_code", ""), str(e)[:200])
            yield f"data: {json.dumps({'type': 'reply', 'text': msg})}\n\n"
        core.save()
    return StreamingResponse(events(), media_type="text/event-stream")

@mcp.custom_route("/", methods=["GET"])
async def home(req): return HTMLResponse(open("index.html", encoding="utf-8").read(), headers={"Cache-Control": "no-store"})

inner = mcp.streamable_http_app()  # rebuilt so it includes the routes above
