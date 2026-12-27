# Architecture

Status: the frontend, the backend and its PostgreSQL connection are scaffolded with health checks, and the database schema, catalog seed, signup, login, user profiles, evaluation tokens, restaurant and menu search, carts, placing, tracking and cancelling orders, and an authenticated MCP server with tools for search, menus, the cart and orders, a client for language models, an assistant that orders after the user approves, and a website for all of this exist. Everything else below is planned.

## Components

| Component  | Technology                      | Responsibility                                        |
| ---------- | ------------------------------- | ----------------------------------------------------- |
| Frontend   | React, TypeScript, Vite         | Website: chat, cart, orders and profile               |
| Backend    | FastAPI                         | Commerce APIs, recommendations and safety guardrails  |
| MCP server | Official Python MCP SDK         | Exposes ordering capabilities to the agent as tools   |
| LLM client | HTTPX2                          | Talks to Groq, Gemini and Cloudflare Workers AI       |
| Database   | PostgreSQL 16, SQLAlchemy, Alembic | Persistence, data access and schema migrations        |
| Local dev  | Docker Compose                  | Runs the services together                            |
| Tests      | Pytest, Vitest, Playwright      | Backend, frontend and browser tests                   |

## Principles

- Safety and commerce rules are enforced by deterministic backend code, not by the model.
- Dataset IDs are preserved from the raw files through to the database.
- Secrets come from environment variables and never reach the frontend bundle.

## Data model

| Table                 | Key                  | Purpose                                                       |
| --------------------- | -------------------- | ------------------------------------------------------------- |
| `users`               | UUID                 | Accounts. Email is unique, ignoring case                      |
| `profiles`            | `user_id`            | Diet, allergens, spice limit, delivery location and budget    |
| `restaurants`         | Dataset ID (`R001`)  | Catalog                                                       |
| `dishes`              | Dataset ID (`D0001`) | Catalog                                                       |
| `carts`               | UUID                 | One current cart per user, with a version                     |
| `cart_items`          | Cart and dish        | Dishes and quantities in a cart                               |
| `orders`              | UUID                 | Placed orders, their status and a copy of the delivery details |
| `order_items`         | Order and dish       | Dishes as ordered, with copies of the name and price          |
| `order_confirmations` | UUID                 | Previews that a user can approve once, within five minutes     |

PostgreSQL enforces these rules, so application bugs cannot bypass them:

- **Ownership:** an order's confirmation must belong to the same user and be for the same amount.
- **One restaurant:** every item in a cart or order must come from that cart's or order's restaurant.
- **Confirmation:** no order can exist without a confirmation, and a confirmation can place only one order. It lasts at most five minutes, cannot be used after that, and cannot be used again.
- **Copies stay as they are:** triggers reject changes to an order, except to its status and times, and to its items and confirmation.
- **Items:** they can be added only in the transaction that creates the order, cannot be deleted, and must add up to the total when it commits.
- **Lifecycle:** an order starts as `placed` and can only take the steps listed under [Order lifecycle](#order-lifecycle). Recorded times are never rewritten and must agree with the status.
- **Money:** amounts are `NUMERIC(10, 2)` rupees and must be positive.
- **Food safety:** diets, dish types and allergens accept only known values, Jain-friendly dishes must be vegetarian, and spice levels run from 0 to 5.
- **History:** users, restaurants and dishes that appear in orders cannot be deleted.

The database does not enforce the following, so the application must:

- Queries for carts and orders filter by the signed-in user.
- An order's confirmation has been used, and is the second one if the total is above ₹2,000.
- Closed restaurants do not take orders.

Restaurant descriptions are stored exactly as supplied, including the known prompt injections. They are untrusted data and must never be used as instructions.

## Authentication

Endpoints require a signed-in user by declaring a `CurrentUser` parameter. It checks the token and looks the user up on every request. The check itself is in `app/authentication.py`, which the MCP server uses too.

- **Passwords** are stored only as Argon2id hashes. The database rejects any other value. A `NULL` hash means that no password has been set.
- **Tokens** are JWTs signed with HS256. They contain only the user ID, issue time and expiry, and last 60 minutes by default. They cannot be revoked early, so each request must check that the user still exists.
- **Logs:** rejected row values are removed from database errors and from the PostgreSQL log, and SQLAlchemy never logs the rows it reads.
- **Signup** relies on the unique index on `lower(email)` to settle simultaneous requests. It returns `409` for a registered email, which does reveal that the account exists.
- **Login** gives the same answer, after the same amount of work, for a wrong password, an unknown email and an account without a password.
- **Attempt limits per 15 minutes:** 5 failed logins per address and email, 20 per address and 50 per email, plus 10 signups per address. Counts are in memory, so they reset on restart and are not shared between server processes.
- **Hashing** runs 2 at a time in each process, with 8 waiting. Further requests get `503`.
- **Validation errors** never repeat the submitted values.

## Profile

`GET /api/profile` and `PATCH /api/profile` act only on the signed-in user. No request field accepts a user ID.

| Field                   | Accepted values                                                                          |
| ----------------------- | ---------------------------------------------------------------------------------------- |
| `diet`                  | `veg`, `jain`, `eggetarian` or `nonveg`                                                  |
| `allergens`             | `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut` and common words for them |
| `delivery_address`      | 1 to 300 characters, stored on one line                                                  |
| `city`                  | The six cities in the catalog, and former names such as Bangalore                        |
| `latitude`, `longitude` | Decimal degrees within India (6 to 38, 68 to 98), always sent together                   |
| `budget`                | Rupees above 0 with at most two decimals. Returned as a string to keep it exact          |

- **Partial updates:** omitted fields keep their value and `null` clears one. A single statement writes only the fields sent, so simultaneous updates to different fields are all kept.
- **Not stated is not "none":** a `null` allergen list means that the user has not answered, and `[]` means no allergies. `null` must never be treated as "no restrictions".
- **Unknown input is rejected:** this covers unsupported allergens, the ambiguous "nuts" and misspelled field names. Ignoring them would make users believe that they are protected.
- **Incomplete profiles:** `missing_fields` lists what is still needed to order. Ordering must refuse to continue while it is not empty.
- **Distance and ETA:** coordinates use the same format as the restaurants. Without them, the ETA is unknown and must not be guessed. Changing the address does not change the coordinates, so clients must send both.

## Restaurant and menu search

The rules are in `app/catalog.py`, not in the HTTP routes, so that the MCP tools can use the same functions. What a user can safely eat is decided in `app/safety.py`, which carts use too.

- **Safety first:** the diet and allergens stored in the profile are read on every search and combined with the requested ones. A dish must suit every diet and contain none of the allergens. Responses list the restrictions that were applied.
- **Diets:** `veg` allows vegetarian dishes, `jain` only those marked Jain-friendly, `eggetarian` vegetarian and egg dishes, and `nonveg` everything.
- **Not stated:** without a stored diet and allergen list, searches return `409`. Sending them as filters is not enough.
- **Closed restaurants** are left out of searches, and their menus are empty. This uses the dataset's `is_open` flag. `open_hours` is returned for information but not compared with the time.
- **Untrusted text:** restaurant descriptions are neither returned nor searched, because some contain instructions aimed at an AI assistant. Names come from the same dataset and must also be treated as data.
- **Order:** results are sorted by rating, price or ETA and then by ID, so pages do not repeat or skip results while the catalog stays the same.

### Delivery time

`ETA = prep_minutes + ceil(distance_km × 1.3 ÷ 20 × 60)`

`distance_km` is the straight line (haversine) from the restaurant to the profile's coordinates. The rest is assumed: roads are 1.3 times longer than the straight line, and a scooter averages 20 km/h in the city. Traffic, weather, time of day and the wait for a courier are ignored. The constants are in `app/delivery.py`.

The ETA is `null`, meaning unknown, when the profile has no city or coordinates, when the restaurant is in another city, or when the distance is over 30 km. The last two also cover a city that does not match its coordinates.

## Cart

`app/cart.py` holds the rules, and the HTTP routes only translate requests and commit. Code that calls it must commit too, which lets placing an order and clearing the cart share one transaction.

- **Checks on every addition and update:** the dish exists, suits the stored diet and allergens, its restaurant is open and is the cart's restaurant, the quantity is at most 20, and the total stays within the budget.
- **Transactions:** each change locks the user's cart row, reads the current state, checks everything and only then writes. Changes to one cart wait for each other, and carts of different users do not.
- **Prices are not stored in the cart.** Totals use current prices and exact decimals. An order must copy the prices when it is placed.
- **Version:** `carts.version` goes up whenever the items change and never goes back, not even when the cart is cleared. Confirmations record it, so any change to the cart makes them out of date.
- **Later changes:** if the profile, a price or a restaurant changes, the cart reports `problems` and keeps its items. A cart with problems cannot be ordered.

## Orders

`app/orders.py` holds the rules and, like the cart, leaves the commit to its caller. The MCP tools can call `preview_order` and `place_order` directly.

```text
preview ──> confirmation 1 ──(₹2,000 or less)──> order
                   └──(above ₹2,000)──> confirmation 2 ──> order
```

- **A confirmation is a record of what was shown:** the user, cart version, total, restaurant, items, prices, delivery location, diet and allergens. Its ID is a random UUID. The server never accepts prices or totals from the client.
- **Everything is checked again when placing:** first that the confirmation is the user's, unused, unexpired and for the current cart version. Then the order is worked out again from current data, which applies the cart rules, the budget and the delivery range, and must match the record. Any difference is refused, even a lower price. A different ETA alone is accepted.
- **Expiry** uses the database clock at the moment of checking, not at the start of the transaction, because a request may have waited for a lock.

### Transaction

1. Lock the cart row. Other attempts and cart changes by the user wait.
2. Check the confirmation. If it was already used, return what it led to.
3. Lock the profile, dishes and restaurant with `FOR SHARE`. Prices, allergies and opening cannot change until the commit, but other users can order the same dishes.
4. Work out the order again and compare.
5. Save the order and its items, mark the confirmation as used and clear the cart.
6. Commit. A failure at any step undoes all of them, and the confirmation can be tried again.

### High-value orders

Above ₹2,000, the first confirmation returns `second_confirmation_required` with a new ID, valid for another five minutes. Only that ID can place the order, after all the checks have been repeated.

**Contract for the MCP server:** the assistant must show the details and wait for a new message from the user before each confirmation. The server guarantees two separate steps, but it cannot tell whether a person approved them. The MCP server or agent must ensure that both do not happen within one turn.

The profile's budget still applies. An order above it is refused, however often it is confirmed.

## Order lifecycle

```text
placed ──> accepted ──> preparing ──> out_for_delivery ──> delivered
   └───────────┴────────────┴──> cancelled
```

`app/lifecycle.py` holds the rules and `app/simulator.py` runs them in the background. The MCP tools can call `list_orders`, `get_order` and `cancel_order` in `app/orders.py`.

- **Due times are stored.** `orders.next_step_at` says when the next step is due. Every second, a background thread moves on the orders that are due, up to 100 in each transaction. Nothing is kept in memory.
- **Restarts:** orders catch up on every step they missed. Each step records the time it was due, not the time of the restart, so the history is the same as without one.
- **Several servers** can run the simulator. Each locks the orders it works on, and the others skip them.
- **Cancelling** locks the order and first takes any steps that are already due. An order that should have left by now is refused even if the simulator is late.
- **Timings** come from the settings and apply when a step is scheduled, so a change affects an order from its following step. While the simulator is off, orders stay as they are and can be cancelled. Turning it on again makes them catch up.
- **Reads** never change an order, so a status can be up to one interval behind.

The triggers protect against mistakes in the application. The database role that the application uses owns the tables, so it could still disable them or use `TRUNCATE`.

## MCP server

`app/mcp_server.py` uses the official Python MCP SDK and serves Streamable HTTP at `/mcp`, inside the same FastAPI application as the REST API. Its tools are in `app/mcp_tools.py`.

- **Stateless:** each request is complete by itself. There are no sessions, so any server process can answer and no identity is kept between requests. Responses are plain JSON.
- **Authentication:** FastAPI dependencies do not run for `/mcp`. The SDK calls `BearerTokenVerifier` for every request instead, which accepts exactly the tokens that the REST API accepts, from logins and from `/api/eval/token`.
- **Current user:** tools call `current_user_id()`. The SDK keeps the user in a context variable, which is separate for each request, including in worker threads. Tools must never accept a user ID as an argument, because the model chooses the arguments.
- **No OAuth discovery:** clients must be given a token. The server does not publish where to get one, because the REST API is not an OAuth server.
- **Hostnames:** `/mcp` answers only to the names in `MCP_ALLOWED_HOSTS`, and to browsers only from `CORS_ORIGINS`. This stops DNS rebinding, in which a website points its own domain at a local server.
- **Startup:** FastAPI does not run the startup code of a nested application, so `lifespan` in `app/main.py` starts the MCP session manager.

- **Limits:** `RateLimitMiddleware` allows 600 requests a minute for each user and 3,000 for each address. It runs before authentication, so floods with invalid tokens never reach the database. The limit for an address is higher because a whole evaluation can come from one. Like the login limits, counts are in memory for each server process. Requests over 64 KB are refused, and so are batches, which would get past the limits.

### Tools

The eight tools contain no business rules. Each opens a database session, calls the same service function as the REST route, commits if it changed something, and returns the same response model. Tests compare the two interfaces.

- **Schemas:** a tool's arguments are generated from the model that the service already validates, such as `RestaurantFilters`. A new filter therefore appears in both interfaces.
- **Cart changes:** `add_to_cart` has an `action`. Repeating `set` is safe, but repeating `add` adds more, so assistants are told to use `set` for retries and corrections.
- **Orders:** `place_order` accepts only a `confirmation_id`. There is no argument such as `confirmed`, because the model could set it by itself. The [rules for confirmations](#orders) are those of the service. The descriptions tell the assistant to wait for the user, and the tool hints mark `place_order` and `cancel_order` as destructive, so that applications can ask the user themselves.
- **Latest order:** `track_order` works without an ID, because an assistant in a new conversation does not know any.
- **Errors:** the SDK reports failures only as text. `ToolServer` returns JSON with a `code` as that text, so that an assistant can react to `over_budget` differently from `restaurant_closed`. Crashes are logged, and the assistant learns only that the tool failed. It is not sent as structured content, which must fit the tool's output schema. MCP Inspector checks that even for errors, and dropped such answers.
- **Unknown arguments:** the SDK ignores them. `ToolServer` refuses the call, because a misspelled `allergens` would otherwise silently drop a safety filter.
- **Untrusted text:** restaurant descriptions contain prompt injections and are never returned. Names are returned, and the server instructions tell the assistant to treat them as data. That is only advice to the model. The protection is that every rule is enforced by the services.

## Language models

`app/llm` sends a conversation to a language model and returns its answer. It is not an agent: it never runs tools and remembers no conversation. [Genie](#genie) does both.

```text
LlmClient ──> provider 1 ──(failure)──> provider 2 ──> Reply
```

- **One format:** Groq, Gemini and Cloudflare all document an endpoint for Chat Completions, so `ChatCompletionsProvider` serves all three. The rest of the app uses the types in `app/llm/types.py`. `MockProvider` implements the same interface offline.
- **Fallback:** the providers in `LLM_PROVIDERS` are asked in order, once each. A limit, timeout, outage, refused request or unusable answer leads to the next one. When none is left, `NoAnswerError` carries every failure and the seconds until a provider can be asked again.
- **No duplicate tool runs:** an answer is checked completely before it is returned, and answers from failed attempts are dropped. The caller therefore sees tool calls from only one provider. The agent must run each returned call once and add its result to the conversation. Orders are also protected by [single-use confirmations](#orders).
- **Resting:** after a limit, timeout or outage, a provider is skipped for the time in its `Retry-After` header, or else for `LLM_REST_SECONDS`. This is kept in memory for each client.
- **Timeout:** `LLM_TIMEOUT_SECONDS` covers a whole attempt. With three providers, an answer can take three times as long.
- **Checks:** tool arguments must be a JSON object, the tool must be one that was offered, and call IDs must be unique. Arguments are not compared with the tool's schema, because the MCP server does that. Structured answers are validated with Pydantic, whatever the provider promises.
- **Tools and structured answers** cannot be requested together, because Groq does not support it.
- **Conversation:** the caller sends the whole conversation each time, so any provider can continue it. Gemini requires its signature on tool calls. It is kept with the call, sent back only to Gemini, and replaced by the value that Google documents when another provider made the call.
- **Models:** `app/llm/models.py` lists the models that may be used, all with a free tier. There is no default, and any other model stops the backend at startup.
- **Records:** each reply has the provider, model, latency, tokens, and what the tokens would cost on a paid plan. Logs contain the same facts, but never keys, conversations or the text of provider errors. Tokens of failed attempts are not counted.

## Genie

`app/agent` is the assistant behind `POST /api/chat`. It connects to `/mcp` over HTTP with the user's own token, like any other MCP client, and has no other access to carts or orders.

```text
message ──> model ──> tool calls? ──no──> reply
              ^            │yes
              └── result ──┴── Guard ──> MCP server
```

- **The model suggests and code decides.** `Guard` checks every tool call. The prompt is only advice, because a model can ignore it.
- **Approval:** the model can only start a question. A successful `preview_order` or a request to cancel ends the turn, and code writes the question from the tool result. Code reads the next message: "yes" acts without a model call, "no" and any other message drop the question, and a vague answer is asked again. Every word must be known, so "yes, but make it three" is not a yes. The question is kept in the user's conversation on the server.
- **Order rules stay in the order service:** it refuses an approval if the cart, a price or the address changed, asks again above ₹2,000, and uses each confirmation once. After a lost answer, a second "yes" therefore cannot order twice. Cancelling checks the owner and the status when asking and again when acting.
- **Known dishes only:** a dish can be added only after a menu showed it in the same conversation. This stops invented IDs.
- **Limits from the conversation:** code reads budgets and allergies from the user's own words, and remembers the allergies and diets that the model sends as filters. They are added to every search. Before asking for approval, code checks the total, the prices and, with a fresh menu, the allergies and diet. If that check fails, nothing is offered. Allergies cannot be removed within a conversation.
- **Delivery time, spice level and quantity:** `wishes.py` reads them from the user's own words, and the conversation on the server keeps them until the user changes them in clear words. The model can only make them stricter.
  - *Search and menus:* the limits are added to every call, and a new limit makes earlier menus invalid. So a dish outside them cannot be added.
  - *Preview and order:* code reads the menu again and compares each dish, also for the button of the website, and once more after the final "yes".
  - *Quantity:* the next dish is added as often as the user asked, also if it is a substitute. If that is above the budget or the limit of 20, nothing is added, and Genie asks.
  - *Unclear wishes*, such as "not too spicy" or "here within 25", are asked back by code before any search.
- **Reasons for finding nothing:** an empty search checks which limit causes it, and returns that as `nothing_because`. An answer that blames another limit is not shown.
- **Unusable answers:** after an empty answer such as ".", an invented reason or an unverified price, the model gets one more try. Then code writes the answer from the tool results of the turn.
- **Unknown allergies:** the catalog records seven allergens. If the user names another one, such as sesame, code explains that it cannot be checked, and offers no food for the rest of the conversation: search, menus, adding and ordering are refused, and the model's own suggestions are not shown. The cart, removing dishes, tracking and cancelling still work. Known allergens in the same message are kept as filters.
- **Verified replies:** a reply with a price, time or order status that nobody stated is not shown. The model gets one more try. Then the user gets the tool results themselves, or a fixed text if there are none.
- **Private data:** the model never gets the delivery address or the confirmation ID.
- **Repeats:** an identical call is refused within one message, so that a confused model cannot add a dish twice.
- **Pointless searches:** if a search found nothing, one with the same or stricter filters cannot find anything either. `lookups.py` compares the filters and refuses it without asking the database. An empty result also tells the model to say so and offer an alternative. After four lookups in one message that brought nothing new, searches are refused, and menus after five.
- **Limits:** 8 model calls, 12 tool calls and 90 seconds for one message. The last call gets no tools, and neither does the one after a refused extra search, so the model has to answer. If it still does not, the user gets a fixed text that says whether anything was found and whether the cart changed.
- **Language:** `language.py` recognizes the user's language by its script or common words, and tells the model. An answer that is clearly in another language is asked for once more, and then shown as it is. Unknown languages, and users who ask for a language, are left to the model. Texts from code, such as the approval question, are always in English.
- **Budget:** search results contain the budget of the profile, so that the model can say at once that ten portions are too many. This is only information. The cart and order services enforce it.
- **Unknown outcomes:** if the connection breaks or time runs out during a tool call, the history says that it may have worked.
- **History** is kept by the server, and clients cannot send one, because it could contain invented approvals. What was said is always kept. Older tool results are dropped beyond 8,000 characters. Another user's conversation looks like one that does not exist.
- **Database connections:** the endpoint returns its connection before it waits for the model. Otherwise a few waiting chats could take all of them, and the tools would get none.
- **Logs** contain the status, tool names, tokens and estimated cost, but never the conversation or the token.

### Streaming

`POST /api/chat/stream` sends each step while it happens, and then the reply.

- **Checked before shown:** the reply is sent in one piece, after its prices, times and order statuses were verified. Showing the model's words while it writes would show mistakes that are then taken back.
- **Runs once:** `TurnRunner` answers each message in its own task, which does not depend on a connection. The browser chooses a `message_id`, and the same user and ID always lead to the same turn. Reusing an ID for other text is refused.
- **Interruptions:** a turn remembers its events, so a browser that lost its connection follows it again from the beginning with a `GET`, which cannot start anything. Finished turns are kept for two hours, and at most 1,000 of them.
- **Early errors:** problems such as a busy conversation or too many messages are found before the stream starts, so they have normal status codes.
- **Review order button:** it creates the same question as asking Genie, but in code. The checks for allergies and budgets from the conversation therefore apply, and ordering works while no language model does.
- **Not sent:** the confirmation ID. A browser cannot approve anything except through the conversation.

Known limits:

- Conversations and turns are in memory. They are lost on restart and not shared between server processes.
- The check of the reply compares numbers, not meaning. It cannot notice a real price on the wrong dish.
- Spending limits and allergies are read from clear phrases only. Other wishes, such as spice level, depend on the model.
- Allergies are read from English phrases such as "allergic to", "sesame allergy" and "sesame-free". Other wordings, such as "sesame makes me ill" or only "also sesame" in a later message, count only if the model sends them as a filter.
- An unknown word after "allergic to" is treated as an allergy, so a misread message can block a conversation. The user then has to start a new one.
- Approval words are English and a few Hindi ones. The fixed texts are only in English.

## Website

`frontend/src` is one React application. It keeps no rules of its own: prices, limits and permissions always come from the backend.

| Path                 | Page                                                    |
| -------------------- | ------------------------------------------------------- |
| `/login`, `/signup`  | The only pages without a login                          |
| `/`                  | Chat, with the cart beside it or, on a phone, over it   |
| `/orders`            | Tracking and cancelling                                 |
| `/profile`           | Diet, allergies, address and budget                     |

- **Session:** the token is in `sessionStorage`, so it belongs to one tab and is gone when the tab closes. A script injected into the page could read it, which an `HttpOnly` cookie would prevent. Cookies would need protection against cross-site requests in every endpoint, so this is left for later. React escapes all text, and the site loads no scripts from elsewhere.
- **Ended session:** any `401` leads to the login page. The conversation and unsent text are kept for the same user, and deleted if somebody else logs in or the user logs out.
- **Lost connection:** once a message may have arrived, the browser only asks for its answer. If the backend does not know the message, the user decides whether to send it again, and it keeps its ID.
- **Approval:** a new question puts the focus on its heading, never on a button, so a double click or Enter cannot approve the second question. Changing the cart hides the buttons of an old preview. The order service would refuse it anyway.
- **Orders** are read again every 5 seconds while one is on its way and the tab is visible.
- **Accessibility:** the browser tests check every page with axe, on a desktop and a phone size.

## Evaluation users

`POST /api/eval/token` creates a user and a complete profile in one transaction and returns a normal access token. The [README](../README.md#evaluation-tokens) describes the contract and the synthetic delivery locations.

- **Same rules as real users:** profiles use the same validation, and tokens use the same signature, expiry and `CurrentUser` check. The MCP server can therefore verify both kinds in the same way.
- **No password login:** the password hash is `NULL`. The email ends in `@eval.invalid`, a reserved domain that signup and login both reject.
- **Open to anyone:** the contract has no credentials. A token gives access only to the new, empty account, and each address can create 600 in 15 minutes.
- **No automatic cleanup:** evaluation users stay in the database after their tokens expire.

## Database health check

`GET /api/health/db` returns `200` when PostgreSQL accepts a new session and `503` otherwise. It answers within 3 seconds. `GET /api/health` never uses the database.

- **Deadline:** the client enforces it. A connection attempt is cancelled after 2 seconds, which leaves time to respond even when the API is busy. Server-side limits such as `statement_timeout` do not help when PostgreSQL is frozen.
- **No query:** the check completes a login and disconnects. Cancelling a query against a frozen server took 13 seconds in testing, because Psycopg waits for the server to acknowledge the cancellation. Cancelling a connection attempt closes the socket immediately and leaves no query behind.
- **Bounded resources:** concurrent requests share one attempt, so each API process opens at most one probe connection. The check runs on the event loop and does not occupy request worker threads.
- **Separate from the session pool:** the check does not report whether the application's own connection pool is exhausted.

The deadline covers only this endpoint. Endpoints that use a database session can still wait on a frozen server and need their own limits when they are added.
