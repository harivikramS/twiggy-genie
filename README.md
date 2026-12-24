# Twiggy Genie — Safe AI Food Ordering over MCP

**Live App:** https://twiggy-genie-production-85db2500.up.railway.app  
**MCP Endpoint:** `https://twiggy-genie-production-85db2500.up.railway.app/mcp`  
**Health Check:** https://twiggy-genie-production-85db2500.up.railway.app/health

Twiggy Genie connects a seeded **120-restaurant / 3,000-dish** Indian food commerce backend, a per-user **Streamable HTTP MCP server** (`/mcp`), and **Genie**, a warm-editorial Swiggy-style streaming web agent with **46 unique local dish photos** that uses the exact same MCP tools.

## Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env                     # see .env.example for all variables
export LLM_API_KEY="your-groq-api-key"   # PowerShell: $env:LLM_API_KEY="..."
export DEMO_TIME="13:00"                 # optional: simulate 13:00 IST open hours
uvicorn server:app --port 8000           # Windows fallback: python -m uvicorn server:app --port 8000
```

Open **http://localhost:8000** for the Genie web app.
Environment template: [.env.example](.env.example). Optional overrides: `LLM_URL` (default Groq OpenAI-compatible endpoint), `LLM_MODEL` (default `openai/gpt-oss-120b`; live demo uses `openai/gpt-oss-20b`), `IN_PRICE` / `OUT_PRICE` (USD per 1M tokens for `evals.py`).

## Test Logins & Demo Access

The live app works directly in an incognito window with **no pre-existing cookies**:
- **Web UI (1-click):** Click **Try demo profile** on the signup screen to auto-fill a safe vegetarian + peanut-free Bengaluru profile (`budget ₹500`), then submit.
- **Custom signup API:** `POST /api/signup` with `{"email":"you@example.com","password":"password123","diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500,"address":"MG Road"}`.
- **Automated / MCP test token:** `POST /api/eval/token` (see below).

## Dataset Verification (`twiggy_genie_v1`)

All JSON files under `data/` match `twiggy_genie_v1.zip` byte-for-byte with original IDs preserved:
- `data/restaurants.json` — **120 restaurants** (`R001`–`R120`) across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune (9 permanently closed, 8 contain prompt-injection text in `description`).
- `data/dishes.json` — **3,000 dishes** (`D0001`–`D3000`, 25 per restaurant, 768 Jain-friendly, 7 allergens: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`).
- `data/intents.json` — **40 sample intents** with user profiles and expected guardrails.

## Connecting an External MCP Client

Get a fresh test bearer token while the server is running:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Connect **MCP Inspector**, **Claude Desktop**, or **Cursor** to `http://localhost:8000/mcp` (Streamable HTTP) with header:

```text
Authorization: Bearer <token>
```

Exposed MCP tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

## Requirements Coverage

- **M1 Auth & profile:** Sign up/log in (`scrypt` salted password hashes), per-user isolation, editable diet/allergens/city/budget/address (`/api/signup`, `/api/login`, `/api/me`, `/api/profile`).
- **M2 Commerce API:** Filters (cuisine, veg, price, rating, spice, ETA = prep + distance travel), closed-restaurant enforcement, order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` + `CANCELLED`).
- **M3 MCP server:** Typed Pydantic schemas, bearer auth (`401` on `/mcp` without valid token), per-user single-use confirmation IDs that expire in 5 min and invalidate on cart edits.
- **M4 Genie agent:** Multi-turn tool calling over `/mcp`, clarifying questions on ambiguous requests, explicit cart preview and `"yes"` required before `place_order`.
- **M5 Guardrails in code:** Diet & allergen checks on add/preview/place/group-add; ₹2,000 double confirmation; restaurant `description` never returned to the LLM; chat-stated limits & allergens enforced in code.
- **M6 Evals:** Reproducible `evals.py` covering `N=30` intents (honest results below).
- **G1–G3:** Streaming SSE replies with collapsible tool-call trace & safety receipt; `"your usual"` preference memory from past orders; live SSE order tracking pushed into the chat (`/api/orders/{oid}/stream`).
- **Bonus:** Hinglish support (`haan`/`haan ji`), Voice input/output (Web Speech API), time-of-day greeting & suggestions, and Group Orders via shareable `/?group=CODE` link (host guardrails enforced on every friend's add).

## Tests & Verification

```bash
pytest -v           # 8 passed (guards, confirmation expiry/replay, all 8 prompt injections, isolation, lifecycle cancel block, case-insensitive auth/bearer, cuisine/token search, ₹2,000 double-confirm, closed restaurants, group orders)
python smoke.py     # SMOKE OK (stop server first; uses scripted LLM, no API key needed)
python evals.py     # N=30 end-to-end eval against running server
```

## Deployment (Render / Docker)

- Health check endpoint: `GET /health` → `{"status":"ok","restaurants":120,"dishes":3000,"mcp":"/mcp"}`.
- One-click blueprint included in [render.yaml](render.yaml); environment variable template in [.env.example](.env.example).
- Docker:
  ```bash
  docker build -t twiggy-genie .
  docker run -p 8000:8000 -e LLM_API_KEY="..." -e DEMO_TIME="13:00" twiggy-genie
  ```

## Eval Results (Honest Baseline + Fix Verification)

Full `N=30` baseline run (`openai/gpt-oss-120b` on Groq free tier, `DEMO_TIME=13:00`):

```text
success 18/30, violations 0, avg tools 1.3, avg latency 18.3s, cost $0.0000
```

*(Cost shows `$0.0000` because `IN_PRICE` / `OUT_PRICE` were unset; latency includes Groq free-tier 429 retry backoffs.)*

**Root-cause fixes applied after reviewing baseline failures:**
1. **Tool schema `HTTP 400` (`#6`, `#16`):** The model passed `null` for `min_rating` (`float = 0`). Changed `min_rating`, `min_spice`, `max_spice` to `| None = None` in [server.py](server.py) and stripped `None` args in [genie.py](genie.py).
2. **Search recall (`#13`, `#27`, `#15`, `#29`):** Updated `core.search()` to match multi-word query tokens across dish name, restaurant name, **and cuisine** (still excluding `description`).
3. **Agent prompt (`#2`, `#9`, `#23`, `#30`):** Instructed Genie not to put diet/allergen words in `query` (already enforced by code) and to match the user's language (English vs Hinglish).

**Post-fix verification:**
- `openai/gpt-oss-120b`: **`#1–#4` all PASS (`#2` flipped FAIL → PASS)** before Groq's 100 RPD free-tier cap hit — 0 violations, clean English replies.
- `openai/gpt-oss-20b`: live smoke eval **`N=1` PASS (0 violations, 7.5s, 4 tool calls)**.
- Re-run `python -u evals.py` after quota resets (or on a higher-tier key) to capture a full 30-intent post-fix scorecard.

*(Dataset note: in `twiggy_genie_v1`, Mumbai & Hyderabad have 0 Dessert dishes, and Delhi & Pune have 0 Biryani dishes, so those intents legitimately trigger "not available / alternative" rather than a preview.)*

## Walkthrough Notes

- **Why the confirmation ID lives in code:** Prompts can be bypassed or hallucinated; binding `confirmation_id` to `(user_id, cart_sha256, expiry)` in `core.py` and withholding `place_order` from the LLM inside Genie guarantees no order is placed without explicit approval of the exact current cart.
- **How Genie decides to ask vs act:** Vague or empty-cart relative requests (e.g., `"something nice"`, `"make it two"`) ask one short question; concrete safe requests search → add → preview → print a code-built safety receipt → wait for `"yes"`.
- **One eval failure and what changed:** Intents `#6` and `#16` failed with Groq `HTTP 400` (`min_rating: expected number, got null`), and `#2` failed because the model put `"jain"` in `query`. Fixed via nullable numeric MCP parameters, `None`-arg stripping, cuisine-aware token search, and explicit system instructions.

## Feature Status

| Requirement | Feature | Status |
|---|---|---|
| **M1** | Auth & profile (`scrypt`, case-insensitive email, editable diet/allergens/city/budget/address, per-user isolation) | Live |
| **M2** | Commerce API (filters, ETA = prep + distance, closed-restaurant block, order lifecycle simulator) | Live |
| **M3** | Remote MCP server (`/mcp`, Streamable HTTP, typed schemas, case-insensitive bearer auth, all 8 required tools) | Live |
| **M4** | Genie agent (multi-turn, clarifying Q, preview + explicit `"yes"` before `place_order`) | Live |
| **M5** | Code-level guardrails (allergens, diet, ₹2,000 double confirm, stripped descriptions, chat limit parser) | Live |
| **M6** | Reproducible eval script (`evals.py`, `N=30`) | Live (`18/30` baseline + post-fix spot checks; refresh full run on fresh quota) |
| **G1** | Streaming SSE replies with collapsible tool-call traces & verified Safety Receipt | Live |
| **G2** | Preference memory (`"your usual"` from past safe orders) | Live |
| **G3** | Live order tracking pushed into chat via SSE (`/api/orders/{oid}/stream`) | Live |
| **Bonus** | Hinglish, Voice input/output (Web Speech API), Time-of-day suggestions, Group orders (`/?group=CODE`) | Live |
| **UX** | Swiggy-style responsive portal (desktop/tablet/mobile), 46 unique local dish photos, Safety Matrix modal, branded 404/500 & offline handling | Live |

## AI Usage Log

- **Runtime AI (Genie agent):** Groq OpenAI-compatible API (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`) for natural-language understanding and MCP tool calling. All safety enforcement, confirmation IDs, pricing, ETA, and safety receipts run deterministically in Python (`core.py`), never by the LLM.
- **Development assistance:** Used AI coding assistant (Antigravity) for auditing requirements, debugging Python 3.12 import ordering and MCP schema `null` handling, building the responsive Swiggy-style `index.html`, generating 13 unique local dish hero photos (remaining 33 fetched from Wikimedia Commons/Wikipedia), setting up Railway deployment, and expanding unit tests.
- **Verification performed:** Every change was checked with `pytest -v` (8/8 passing), `smoke.py`, `node --check`, CSS/HTML balance audits, and live HTTPS checks against Railway (`/health`, `/`, `/api/meta`, all 46 images, `/mcp` JSON-RPC contract, and live `/chat`).

## Limits

- Local `state.pkl` persistence (single worker only; swap for Postgres before multi-worker production deployment).
- An external MCP client can technically call `preview_order` then `place_order` without a human prompt; Genie blocks this for its own chat.
- Allergen checks rely on the dataset's listed `allergens` field.
