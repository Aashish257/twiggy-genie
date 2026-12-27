# Twiggy Genie

An MCP-powered AI food ordering agent with conversational ordering, secure commerce APIs, personalized recommendations, deterministic safety guardrails, and automated evaluations.

> **Status:** the website, Genie, the API and the eight MCP tools are complete, and ready to deploy as one service. Genie understands requests in plain language, fills the cart, and orders or cancels only after the user approves.

**[Architecture](ARCHITECTURE.md)** · **[Deployment and rollback](docs/deployment.md)** · **[Evaluation](backend/evals/README.md)** · **[Design notes](docs/architecture.md)**

## Objectives

- **Conversational ordering:** find restaurants and dishes and place orders in natural language.
- **Secure commerce APIs:** validate every request on the server.
- **Personalized recommendations:** suggest dishes that suit the user's preferences.
- **Deterministic guardrails:** enforce safety rules in code, not by relying on the model.
- **Automated evaluations:** measure agent behaviour repeatably.

## Stack

| Area              | Technology                      |
| ----------------- | ------------------------------- |
| Frontend          | React, TypeScript, Vite         |
| Backend           | FastAPI                         |
| Database          | PostgreSQL 16, SQLAlchemy 2, Psycopg 3, Alembic |
| Agent tools       | Official Python MCP SDK         |
| Language models   | Groq, Gemini, Cloudflare Workers AI |
| Local environment | Docker Compose                  |
| Production        | One Docker image, prepared for Render and Neon |
| Testing           | Pytest, Vitest, Playwright      |

## Repository layout

```text
backend/    FastAPI application and MCP server
frontend/   React application
data/       Local dataset (raw files are not tracked)
docs/       Project documentation
scripts/    Check of a running deployment
```

## Getting started

You need Python 3.12 with `venv`, Node.js 22.22 or later with npm, and Docker with Docker Compose. On Ubuntu 24.04, `sudo apt-get install python3.12-venv` adds `venv` support.

Install everything from the repository root:

```bash
cp .env.example .env    # then set POSTGRES_PASSWORD and JWT_SECRET in .env

cd backend
python3.12 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.lock
.venv/bin/pip install --no-deps -e .

cd ../frontend
npm ci
```

Both installs use exact, checksummed versions from `backend/requirements.lock` and `frontend/package-lock.json`. After changing dependencies in `backend/pyproject.toml`, regenerate the backend lock with [pip-tools](https://pip-tools.readthedocs.io/) on Python 3.12, from `backend/`:

```bash
pip-compile --extra=dev --generate-hashes --strip-extras --output-file=requirements.lock pyproject.toml
```

The dataset is needed only to seed the database. To add it, follow [data/README.md](data/README.md).

## Run

Start PostgreSQL from the repository root and wait until it is healthy:

```bash
docker compose up -d --wait db
```

Create the tables, then load the 120 restaurants and 3,000 dishes:

```bash
cd backend
.venv/bin/alembic upgrade head
.venv/bin/python -m app.db.seed
```

Then start each server in its own terminal, also from the repository root:

```bash
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000 --no-proxy-headers
```

```bash
cd frontend && npm run dev
```

Open <http://localhost:5173>. Create an account, fill in your profile, and ask Genie for food. The API docs are at <http://localhost:8000/docs>.

| Endpoint                | Purpose                       | Responses                                                   |
| ----------------------- | ----------------------------- | ----------------------------------------------------------- |
| `GET /api/health`       | Check the API process only    | `200`                                                       |
| `GET /api/health/db`    | Check the database connection | `200`, or `503` if the database is unavailable              |
| `POST /api/auth/signup` | Create an account             | `201` with a token, `409` if the email is taken             |
| `POST /api/auth/login`  | Log in                        | `200` with a token, `401` if the email or password is wrong |
| `GET /api/profile`      | Read your own profile         | `200`, with `null` for anything not set                     |
| `PATCH /api/profile`    | Change the fields you send    | `200` with the updated profile, `422` for invalid input     |
| `POST /api/eval/token`  | Create an evaluation user     | `200` with a token, `422` for invalid input                 |
| `GET /api/restaurants`  | Find open restaurants with dishes you can eat | `200`, or `409` if the profile is incomplete |
| `GET /api/restaurants/{id}/menu` | List the dishes you can eat | `200`, or `404` if the restaurant does not exist     |
| `GET /api/cart`         | View your cart                | `200`, also when it is empty                                |
| `POST /api/cart/items`  | Add a dish: `{"dish_id": "D0001", "quantity": 2}` | `200` with the cart, `404` or `409` |
| `PATCH /api/cart/items/{dish_id}` | Set a quantity: `{"quantity": 3}` | `200` with the cart, `404` or `409`   |
| `DELETE /api/cart/items/{dish_id}` | Remove a dish      | `200` with the cart, `404` if it is not there               |
| `DELETE /api/cart`      | Clear the cart                | `200` with the empty cart                                   |
| `POST /api/orders/preview` | Show what would be ordered | `200` with a `confirmation_id`, or `409`                    |
| `POST /api/orders`      | Order: `{"confirmation_id": "..."}` | `201` with the order, `202` if a second confirmation is needed, `200` for a repeat, `404` or `409` |
| `GET /api/orders`       | List your orders, newest first | `200`                                                      |
| `GET /api/orders/{id}`  | Track an order                | `200`, or `404`                                             |
| `POST /api/orders/{id}/cancel` | Cancel an order        | `200` with the order, `404`, or `409` if it is too late     |
| `POST /api/chat`        | Talk to Genie: `{"message": "..."}` | `200` with the reply, `404`, `409` or `429`         |
| `POST /api/chat/stream` | The same, showing each step while it happens | `200` with events, `404`, `409` or `429`   |
| `GET /api/chat/turns/{message_id}` | Follow an answer again after a lost connection | `200` with events, or `404`   |
| `GET /api/chat/{conversation_id}` | Read a conversation | `200`, or `404`                                             |

Signup and login take a JSON `email` and `password`. They can also return `422` for invalid input, `429` after too many attempts, or `503` when the server is busy. Send the token to protected endpoints, such as the profile, as `Authorization: Bearer <token>`. They return `401` without a valid one.

`--no-proxy-headers` stops clients from faking their address to avoid the attempt limits. In production, `FORWARDED_ALLOW_IPS` lists the trusted proxies instead. See [the deployment guide](docs/deployment.md#settings).

The database check answers within 3 seconds, even if PostgreSQL accepts connections but has stopped responding. See [the design notes](docs/architecture.md#database-health-check).

### Evaluation tokens

Automated evaluations get a fresh user with a complete profile from one request, without signing up:

```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400}'
```

```json
{"token": "eyJ..."}
```

- `diet`, `allergens` and `city` are required. Use `[]` for no allergies. `budget` can be left out or `null`.
- Every request creates a separate user, even with the same body. Its token works like a login token and expires after `JWT_EXPIRY_MINUTES`.
- These users have no password, so they cannot log in.
- Each address can request 600 tokens in 15 minutes. Further requests get `429` with a `Retry-After` header.

The request has no delivery address, so every evaluation user in a city gets the same made-up location in its centre. This keeps delivery times repeatable:

| City      | Latitude | Longitude |
| --------- | -------- | --------- |
| Bengaluru | 12.9716  | 77.5946   |
| Chennai   | 13.0827  | 80.2707   |
| Delhi     | 28.6139  | 77.2090   |
| Hyderabad | 17.3850  | 78.4867   |
| Mumbai    | 19.0760  | 72.8777   |
| Pune      | 18.5204  | 73.8567   |

### Searching restaurants and menus

```bash
curl -G http://localhost:8000/api/restaurants -H "Authorization: Bearer $TOKEN" \
  -d q=paneer -d max_price=300 -d min_spice=3 -d max_eta_minutes=45 -d sort=eta
```

Results always respect the diet and allergens in the user's profile. Filters can add restrictions but never remove them.

| Parameter                | Meaning                                                                         |
| ------------------------ | ------------------------------------------------------------------------------- |
| `q`                      | Words that must all appear in the dish name, restaurant name or cuisine. Menus search dish names only |
| `city`, `cuisine`        | Restaurants only. `city` defaults to the profile's city                         |
| `diet`                   | `veg`, `jain`, `eggetarian` or `nonveg`, in addition to the stored diet         |
| `allergens`              | Allergens to avoid as well as the stored ones. Repeat it for several            |
| `max_price`              | Highest dish price in rupees                                                    |
| `min_rating`             | Lowest rating of the restaurant, or of the dish on a menu                       |
| `min_spice`, `max_spice` | Spice level from 0 to 5                                                         |
| `max_eta_minutes`        | Longest delivery time. Excludes unknown delivery times                          |
| `sort`                   | `rating` (default), `price` or `eta`. Ties are in ID order                      |
| `limit`, `offset`        | Page size from 1 to 50 (default 25) and the number of results to skip           |

A restaurant is listed only if one of its dishes passes every filter by itself. Unknown parameters return `422`.

### Using the cart

Every cart request returns the whole cart at current prices, so there is no need to read it again after a change.

- **One restaurant:** clear the cart before choosing dishes from another one.
- **Quantity:** 1 to 20 of each dish. Adding a dish again increases its quantity.
- **Budget:** a change that raises the total above the profile's budget is refused. A smaller cart is always accepted.
- **Problems:** `problems` lists what must be fixed before ordering, for example after a new allergy was added to the profile. Nothing is removed automatically. Removing dishes and clearing the cart always work.

A refused change returns a readable `detail` and a fixed `code`: `dish_not_found`, `not_in_cart`, `dish_not_allowed`, `restaurant_closed`, `different_restaurant`, `quantity_limit` or `over_budget`. An incomplete profile returns `409` with the code `profile_incomplete`.

### Placing an order

1. `POST /api/orders/preview` checks the cart and returns the restaurant, items, total, delivery address, ETA and a `confirmation_id`. Nothing is ordered. Show it to the user.
2. After the user agrees, send the `confirmation_id` to `POST /api/orders`. It is valid for five minutes.
3. Read `result`:
   - `placed`: the response contains the order, and the cart is now empty.
   - `second_confirmation_required`: the total is above ₹2,000 and **nothing has been ordered**. Ask the user again, then send the new `confirmation.confirmation_id`.

If a response is lost, send the same `confirmation_id` again. It returns the original result and never orders twice.

| Code                     | Status | What to do                                                                        |
| ------------------------ | ------ | --------------------------------------------------------------------------------- |
| `confirmation_not_found` | `404`  | Preview the order. Another user's confirmation gives the same answer              |
| `confirmation_expired`   | `409`  | Preview again                                                                     |
| `confirmation_stale`     | `409`  | The cart, a price, a name, the address, diet or allergens changed. Preview again and show the user the new details |
| `cart_empty`             | `409`  | Add a dish                                                                        |
| `not_deliverable`        | `409`  | The restaurant is in another city or over 30 km away                              |

`dish_not_allowed`, `restaurant_closed`, `over_budget` and `profile_incomplete` also apply, both to the preview and when placing the order.

### Tracking and cancelling

An order goes through `placed`, `accepted`, `preparing`, `out_for_delivery` and `delivered`. A simulator moves it on automatically, by default in 3 minutes from start to finish. The `eta_minutes` of the order is a realistic estimate and does not follow the simulator.

- Responses show when each step was reached, or `null`, and whether the user `can_cancel`.
- `GET /api/orders` accepts `limit` from 1 to 50 (default 25) and `offset`.
- An order can be cancelled until it is `out_for_delivery`. After that, the answer is `409` with the code `order_not_cancellable`. Repeating a successful cancellation returns the same order.
- Another user's order gives the same `404`, with the code `order_not_found`, as one that does not exist.

### Connecting an MCP client

AI assistants connect to `http://localhost:8000/mcp` with the Streamable HTTP transport. Every request needs the same `Authorization: Bearer <token>` header as the REST API, from a login or from `POST /api/eval/token`. The server offers these tools:

| Tool                 | What it does                                                                              |
| -------------------- | ----------------------------------------------------------------------------------------- |
| `search_restaurants` | Finds open restaurants with the same filters as `GET /api/restaurants`                    |
| `get_menu`           | Lists the dishes of one restaurant that the user can safely eat                           |
| `add_to_cart`        | Changes the cart. `action` is `add` (default), `set`, `remove` or `clear`                 |
| `view_cart`          | Shows the cart with current prices, the total, the budget and any problems                |
| `preview_order`      | Shows what would be ordered and returns a `confirmation_id`. Orders nothing               |
| `place_order`        | Orders what a `confirmation_id` describes, or asks for a second confirmation              |
| `track_order`        | Shows an order, or the latest one if `order_id` is left out                               |
| `cancel_order`       | Cancels an order that is not out for delivery yet                                         |

**The assistant must show the preview and wait for the user to agree in a new message before it calls `place_order`.** Above ₹2,000 it must do so twice. The tool descriptions say this, but the server cannot check that a person agreed. An application that runs an assistant must not let it preview and place an order in the same turn.

A refused call has `isError: true`, and its text is JSON with a `code` and `message`, such as `over_budget`. The codes are the same as in the REST API, plus `invalid_arguments` and `restaurant_not_found`.

This example lists the tools and adds a dish:

```bash
cd backend
TOKEN=... .venv/bin/python - <<'EOF'
import asyncio, os
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async def main():
    headers = {"Authorization": f"Bearer {os.environ['TOKEN']}"}
    async with httpx2.AsyncClient(headers=headers) as http:
        transport = streamable_http_client("http://localhost:8000/mcp", http_client=http)
        async with Client(transport) as client:
            print([tool.name for tool in (await client.list_tools()).tools])
            result = await client.call_tool("add_to_cart", {"dish_id": "D0001"})
            print(result.structured_content)

asyncio.run(main())
EOF
```

| Response | Reason                                                                                    |
| -------- | ----------------------------------------------------------------------------------------- |
| `401`    | The token is missing, invalid or expired, or its user no longer exists                    |
| `421`    | The hostname is not in `MCP_ALLOWED_HOSTS`                                                |
| `403`    | A browser sent the request from a website that is not in `CORS_ORIGINS`                   |
| `413`    | The request is larger than 64 KB                                                          |
| `429`    | More than 600 requests in a minute from one user, or 3,000 from one address. Wait for the number of seconds in `Retry-After` |

### Testing with MCP Inspector

[MCP Inspector](https://github.com/modelcontextprotocol/inspector) is the official test client. Start the backend first, then get a token and open the web page from the repository root:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 2500}' \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["token"])')

export MCP_INSPECTOR_SECRET_STORE=memory  # Otherwise it can save the token in a file.
export MCP_INSPECTOR_ALLOWED_HOSTS="$CODESPACE_NAME-6274.app.github.dev"  # Only for Codespaces.
export ALLOWED_ORIGINS="http://localhost:6274,http://127.0.0.1:6274,https://$MCP_INSPECTOR_ALLOWED_HOSTS"
npx -y @modelcontextprotocol/inspector@2.21.0 --web --transport http \
  --server-url http://localhost:8000/mcp --header "Authorization: Bearer $TOKEN"
```

Open the printed address, including its `MCP_INSPECTOR_API_TOKEN`. Turn on the switch on the server's card, then open **Tools**. The token lasts for `JWT_EXPIRY_MINUTES`.

The same checks work without a browser:

```bash
npx -y @modelcontextprotocol/inspector@2.21.0 --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/call --tool-name get_menu --tool-arg restaurant_id=R001
```

**Over public HTTPS**, add the public hostname, without `https://`, to `MCP_ALLOWED_HOSTS` in `.env` and restart the backend. Clients then connect to `https://<hostname>/mcp`. On Render this is automatic. See [the deployment guide](docs/deployment.md).

### Choosing language models

Genie uses these models. By default, `LLM_PROVIDERS` is `mock`, which works offline and needs no key. To use real models:

1. Create a key for one or more providers. The links are in `.env.example`.
2. In `.env`, set each provider's key and model, then list the providers in the order to try them:

   ```bash
   LLM_PROVIDERS=groq,gemini,cloudflare
   ```

3. Check them with a few small requests. This uses 3 requests for each provider, and 1 more for each one after the first:

   ```bash
   cd backend && .venv/bin/python -m app.llm.smoke
   ```

If a provider reaches its limit, fails or gives an unusable answer, the next one is asked. The backend does not start if a listed provider has no key, or if its model is not in `backend/app/llm/models.py`.

- **Cost:** that file lists only models with a free tier, checked on 26 December 2026. A provider can still charge an account that has billing turned on.
- **Limits:** free tiers are small. Groq documents 10 requests and 8,000 tokens a minute, and 100 requests a day, for each of its two models.
- **Privacy:** Google may use free-tier conversations to improve its products. Do not send real personal data.

### Talking to Genie

Send a message with the same token as for the other endpoints:

```bash
curl -X POST http://localhost:8000/api/chat -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"message": "Add a rice dish for at most 300 rupees"}'
```

```json
{"conversation_id": "7f43...", "status": "answered", "reply": "I have added Jeera Rice...",
 "tools": [{"name": "search_restaurants", "code": null}], "model_calls": 4, "retry_after": null, "awaiting": null, "question": null}
```

To continue, send the `conversation_id` with the next message, such as "Make it two". The server keeps the history. **Genie orders or cancels only after you say "yes" in a new message.** `awaiting` in the response is `order`, `cancellation` or `null`, and says what a "yes" would approve. `question` has the details: items, total, address and delivery time. Above ₹2,000, Genie asks twice. "OK" is not enough, and any other message drops the question. If you name an allergy that the menus do not record, such as sesame, Genie says so and offers no food in that conversation.

| `status`            | Meaning                                                                          |
| ------------------- | -------------------------------------------------------------------------------- |
| `answered`          | Genie answered or asked a question                                               |
| `step_limit`, `timed_out` | It took too many steps or too long. The reply says whether the cart may have changed |
| `model_unavailable` | No language model answered. `retry_after` can say how many seconds to wait       |
| `tools_unavailable` | The MCP server cannot be reached. Check `AGENT_MCP_URL`                          |
| `unverified`        | The model twice stated a price, time or order status, and no tool returned anything |

- `tools` lists what Genie really did. A `code` says why a tool did not work.
- `results` holds what the tools returned: `dishes`, the `cart` with its `changes`, and `refusals`. Show facts from here, not from `reply`. The model's text only decides which dishes come first. `GET /api/chat/{conversation_id}` returns the same `results` with each answer.
- A message has 1 to 1,000 characters. Each user can send 60 in 15 minutes, and each address 600.
- `404` means that the conversation does not exist, and `409` that it is still being answered or has reached 30 messages.
- Conversations are forgotten after two hours without a message, and when the backend restarts.

#### Showing the steps

`POST /api/chat/stream` answers with server-sent events. Choose a new UUID as the `message_id` of each message:

```bash
curl -N -X POST http://localhost:8000/api/chat/stream -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"message\": \"Add a rice dish\", \"message_id\": \"$(python3 -c 'import uuid; print(uuid.uuid4())')\"}"
```

| Event           | Meaning                                                                   |
| --------------- | ------------------------------------------------------------------------- |
| `started`       | The `conversation_id` and `message_id`                                    |
| `thinking`      | The model is working                                                      |
| `tool_started`  | Genie uses a tool                                                         |
| `tool_finished` | The tool has answered. `code` says why it refused, and `detail` what it found |
| `reply`         | The last event: the same content as the answer of `POST /api/chat`        |
| `failed`        | The last event if something went wrong                                    |

- The text of the reply comes in one piece, because its prices and times are checked before anyone sees it.
- Closing the connection does not stop the answer. Follow it again with `GET /api/chat/turns/{message_id}`.
- Sending the same `message_id` again never runs Genie twice.
- `{"action": "review_order"}` instead of a `message` asks for approval of the cart. It does not need a language model.

With a real model in `.env` and the backend running on port 8000, this has a short conversation and checks the cart and orders. One test user places an order and cancels it again. It uses about 12 model calls:

```bash
cd backend && .venv/bin/python -m app.agent.smoke
```

## Database

| Task                     | Directory       | Command                                                   |
| ------------------------ | --------------- | --------------------------------------------------------- |
| Check status             | Repository root | `docker compose ps`                                       |
| Stop, keeping data       | Repository root | `docker compose down`                                     |
| Create a migration       | `backend/`      | `.venv/bin/alembic revision --autogenerate -m "message"`  |
| Apply migrations         | `backend/`      | `.venv/bin/alembic upgrade head`                          |
| Load or refresh the catalog | `backend/`   | `.venv/bin/python -m app.db.seed`                         |

The seed command is safe to repeat. It validates the whole dataset first, then inserts new rows and updates rows that differ from the dataset, all in one transaction. It never deletes rows or touches user data, but it does overwrite manual edits to dataset restaurants and dishes.

**`alembic downgrade` drops tables and the data in them.** Use it only on a disposable database.

Data is kept in the `twiggy-genie_postgres_data` Docker volume. **`docker compose down -v` permanently deletes it.**

PostgreSQL applies `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` only when it first creates the volume. Changing them in `.env` later does not change the existing database.

## Production image

One image serves the website, the API and `/mcp`:

```bash
docker build -t twiggy-genie .
```

It applies missing migrations when it starts, and contains no secrets and no dataset. The [deployment guide](docs/deployment.md) has the exact steps for Render and Neon, the limits of their free plans and how to roll back. Check any running deployment with:

```bash
backend/.venv/bin/python scripts/check_deployment.py https://<your-service>.onrender.com
```

## Test and build

| Check            | Directory   | Command            |
| ---------------- | ----------- | ------------------ |
| Backend tests    | `backend/`  | `.venv/bin/pytest` |
| Database tests   | `backend/`  | `.venv/bin/pytest -m integration` |
| Frontend tests   | `frontend/` | `npm test`         |
| Browser tests    | `frontend/` | `npm run test:e2e` |
| Frontend lint    | `frontend/` | `npm run lint`     |
| Type check and production build | `frontend/` | `npm run build`    |

The database tests need PostgreSQL running. Tests that write data create a temporary database and drop it afterwards, so the configured database is not modified. The default backend tests do not.

The browser tests also need PostgreSQL running, and once `npx playwright install --with-deps chromium-headless-shell`. They start their own backend and website on ports 8055 and 5175, with a temporary database, a small test menu and a scripted language model, so they use no quota. They run one at a time, on a desktop and a phone size.

## Evaluation

The 40 official sample intents run end to end with a real language model, from a new user to the order in the database:

```bash
cd backend
.venv/bin/python -m evals.run --mock          # Offline test, about 20 seconds
.venv/bin/python -m evals.run --name first    # The model from .env. Uses quota
.venv/bin/python -m evals.run --resume first  # Continue after a stop or a rate limit
.venv/bin/python -m evals.run --suite supplemental --name first  # Delivery time, spice, quantity
```

It needs PostgreSQL and the [official files](data/README.md), and works in a temporary database. Reports are written to `backend/evals/results/`. [How it works, how cases are judged, and its limits](backend/evals/README.md).

## Configuration

Docker Compose and both applications read the `.env` file at the repository root. Environment variables take precedence. Restart the servers after a change.

| Variable            | Used by          | Default                                       | Purpose                                                              |
| ------------------- | ---------------- | --------------------------------------------- | -------------------------------------------------------------------- |
| `CORS_ORIGINS`      | Backend          | Port 5173 on `localhost` and `127.0.0.1`      | Comma-separated browser origins allowed to call the API directly     |
| `MCP_ALLOWED_HOSTS` | Backend          | `localhost` and `127.0.0.1`, any port         | Comma-separated hostnames at which clients reach `/mcp`              |
| `POSTGRES_USER`     | Compose, backend | `twiggy`                                      | Database user                                                        |
| `POSTGRES_PASSWORD` | Compose, backend | None (required)                               | Database password                                                    |
| `POSTGRES_DB`       | Compose, backend | `twiggy_genie`                                | Database name                                                        |
| `POSTGRES_HOST`     | Backend          | `localhost`                                   | Database host                                                        |
| `POSTGRES_PORT`     | Compose, backend | `5432`                                        | Database port on this machine                                        |
| `POSTGRES_SSLMODE`  | Backend          | `prefer`, in the image `verify-full`          | `disable`, `prefer`, `require` or `verify-full`, which also checks the certificate |
| `WEBSITE_DIR`       | Backend          | None, set in the image                        | Folder with the built website, to serve it with the API               |
| `JWT_SECRET`        | Backend          | None (required)                               | Signs login tokens; at least 32 characters. Changing it logs everyone out |
| `LLM_PROVIDERS`     | Backend          | `mock`                                        | Comma-separated providers in the order to try them: `groq`, `gemini`, `cloudflare`, `mock` |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Backend | None | Needed for each listed provider |
| `GROQ_MODEL`, `GEMINI_MODEL`, `CLOUDFLARE_MODEL` | Backend | None                   | Needed for each listed provider. Only models in `backend/app/llm/models.py` |
| `LLM_TIMEOUT_SECONDS`, `LLM_REST_SECONDS` | Backend | `30`, `30`                     | How long one provider may take, and how long it rests after a failure |
| `LLM_MAX_OUTPUT_TOKENS` | Backend      | `2048`                                        | Longest answer, including hidden reasoning                           |
| `AGENT_MCP_URL`     | Backend          | `http://localhost:8000/mcp`                   | This backend's own MCP server. It receives users' tokens             |
| `AGENT_MAX_MODEL_CALLS`, `AGENT_TURN_SECONDS` | Backend | `8`, `90`                  | Limits for answering one message                                     |
| `ORDER_SIMULATOR_ENABLED` | Backend     | `true`                                        | Whether orders move on automatically                                 |
| `ORDER_SIMULATOR_INTERVAL_SECONDS` | Backend | `1`                                      | How often to look for orders whose next step is due                  |
| `ORDER_ACCEPTED_AFTER_SECONDS`, `ORDER_PREPARING_AFTER_SECONDS`, `ORDER_OUT_FOR_DELIVERY_AFTER_SECONDS`, `ORDER_DELIVERED_AFTER_SECONDS` | Backend | `15`, `15`, `60`, `90` | Time from the previous step, from above 0 to 86400 |
| `JWT_EXPIRY_MINUTES` | Backend         | `60`                                          | How long a login token is valid                                      |
| `BACKEND_URL`       | Vite servers     | `http://localhost:8000`                       | Where `/api` requests are proxied in development and preview         |
| `VITE_API_BASE_URL` | Frontend bundle  | Empty (same origin)                           | Backend URL for direct calls; fixed at build time and publicly visible |

See [ARCHITECTURE.md](ARCHITECTURE.md) for an overview and [docs/architecture.md](docs/architecture.md) for the design of each part. [docs/foundation-audit.md](docs/foundation-audit.md) lists known limitations and the requirements for Milestone 2.
