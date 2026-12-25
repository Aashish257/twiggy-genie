# Architecture

Status: the frontend, the backend and its PostgreSQL connection are scaffolded with health checks, and the database schema, catalog seed, signup, login, user profiles, evaluation tokens, restaurant and menu search, and carts exist. Everything else below is planned.

## Components

| Component  | Technology                      | Responsibility                                        |
| ---------- | ------------------------------- | ----------------------------------------------------- |
| Frontend   | React, TypeScript, Vite         | Conversational ordering interface                     |
| Backend    | FastAPI                         | Commerce APIs, recommendations and safety guardrails  |
| MCP server | Official Python MCP SDK         | Exposes ordering capabilities to the agent as tools   |
| Database   | PostgreSQL 16, SQLAlchemy, Alembic | Persistence, data access and schema migrations        |
| Local dev  | Docker Compose                  | Runs the services together                            |
| Tests      | Pytest, Vitest                  | Backend and frontend tests                            |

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
| `orders`              | UUID                 | Orders and their status                                       |
| `order_items`         | Order and dish       | Dishes as ordered, with copies of the name and price          |
| `order_confirmations` | UUID                 | Requests for a user to approve an exact amount before a time  |

PostgreSQL enforces these rules, so application bugs cannot bypass them:

- **Ownership:** a confirmation must belong to the user who owns the order.
- **One restaurant:** every item in a cart or order must come from that cart's or order's restaurant.
- **Confirmation:** an order cannot move past `pending_confirmation`, except to `cancelled`, without a confirmation time. A confirmation cannot be accepted at or after its expiry, and an order can have only one open confirmation.
- **Money:** amounts are `NUMERIC(10, 2)` rupees and must be positive.
- **Food safety:** diets, dish types and allergens accept only known values, Jain-friendly dishes must be vegetarian, and spice levels run from 0 to 5.
- **History:** users, restaurants and dishes that appear in orders cannot be deleted.

The application must still enforce the following when ordering is built:

- Queries for carts and orders filter by the signed-in user.
- Order status follows `pending_confirmation`, `confirmed`, `preparing`, `out_for_delivery`, `delivered`. The database does not check the sequence.
- Setting `confirmed_at` requires an accepted confirmation, and the order total equals the sum of its items.
- Closed restaurants do not take orders.

Restaurant descriptions are stored exactly as supplied, including the known prompt injections. They are untrusted data and must never be used as instructions.

## Authentication

Endpoints require a signed-in user by declaring a `CurrentUser` parameter. It checks the token and looks the user up on every request.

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
- **Version:** `carts.version` goes up whenever the items change and never goes back, not even when the cart is cleared. A confirmation should record the version and the total, and be refused if either has changed. The version alone does not cover price, profile or opening changes.
- **Later changes:** if the profile, a price or a restaurant changes, the cart reports `problems` and keeps its items. Placing an order must refuse a cart with problems, and must also check that the delivery location is complete and within range.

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
