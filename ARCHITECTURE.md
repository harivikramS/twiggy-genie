# Architecture

```text
Browser (index.html — warm-editorial 3-pane UI + Voice + Group View)
  ├── /chat (SSE)  ──────────► genie.py (tool loop, no place_order tool)
  │                              └── MCP Streamable HTTP client ──► /mcp (server.py)
  ├── /api/orders/{id}/stream ─► SSE live order lifecycle push
  ├── /api/group/* ────────────► shared group cart (host guardrails enforced)
  └── /api/* (REST) ───────────► server.py ──► core.py ──► state.pkl
```

Both REST (`/api/*`) and MCP (`/mcp`) call the exact same `core.py` functions, so there is one source of truth for auth, pricing, ETA, and guardrails.

## Data Model

Static seeded catalog (read-only, loaded from `data/` matching `twiggy_genie_v1` IDs):
- **`restaurants` (`R001`–`R120`):** `id`, `name`, `city`, `cuisine`, `description` *(never exposed to LLM/clients)*, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
- **`dishes` (`D0001`–`D3000`):** `id`, `restaurant_id`, `name`, `veg_type` (`veg`/`egg`/`nonveg`), `jain_friendly`, `spice_level` (`1–5`), `allergens` (`list[str]`), `price`, `prep_minutes`, `rating`.

Runtime state (persisted locally to `state.pkl`; single-worker demo store):
- **`users[uid]`:** `{diet, allergens, city, budget, address, loc}`
- **`accounts[email_lower]`:** `(salt, scrypt_hash, uid)`
- **`tokens[token]`:** `uid`
- **`carts[uid]`:** `{dish_id: qty}` *(single restaurant enforced)*
- **`confirms[confirmation_id]`:** `(uid, cart_sha256, expires_at)` *(single use, 5-min TTL)*
- **`orders[order_id]`:** `{uid, at, total, cancelled, restaurant_id, restaurant_name, items[]}`
- **`groups[code]`:** `{code, host, name, city, items[]}` *(host diet/allergen rules enforced on every add)*

## Key Safety Decisions

- **Confirmation ID in code:** `preview_order` mints a per-user, single-use `confirmation_id` bound to a SHA-256 digest of the cart and a 5-minute TTL. Any cart mutation invalidates it.
- **LLM never gets `place_order`:** Inside `genie.py`, `place_order` is stripped from the model's tool list and invoked only by deterministic code when the immediately following user message matches `YES` (`yes`, `confirm`, `haan`, etc.).
- **₹2,000 double confirmation:** Orders above `₹2,000` return `confirmation_id: null` until re-previewed with `approved_large_total`, which only Genie's approval flow can send after a second `"yes"`.
- **Prompt-injection isolation:** `restaurants.json`'s `description` field is never returned by `search_restaurants` or `get_menu`, eliminating the injection path entirely (verified by unit test against `R007` Dosa Junction 7).
- **Per-user isolation:** Every cart, confirmation ID, order, track, and cancel verifies ownership against the bearer token's `uid`. Group order additions enforce the host's diet, allergen, and closed-restaurant checks.
- **Preference memory (G2):** `place()` records the restaurant and items on each order so `core.usual(uid)` computes the user's most ordered safe dish (re-checked against current diet/allergens).
- **Trade-offs:** Local `state.pkl` and single-process memory (fast for demos/evals; swap for Postgres/Redis before scaling to multiple workers).
