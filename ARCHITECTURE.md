# Architecture

Twiggy Genie lets people order food by chatting with an assistant called Genie. This page explains how the parts fit together. The [design notes](docs/architecture.md) have the details of each part.

## Overview

```mermaid
flowchart LR
    B[Browser: React website] -->|HTTPS| P[Hosting proxy]
    C[Other AI assistants] -->|HTTPS, /mcp| P
    subgraph S[One service]
        W[Website files]
        A[REST API: FastAPI]
        G[Genie: agent and guard]
        M[MCP server: 8 tools]
        R[Order, cart and safety rules]
        O[Order simulator]
    end
    P --> W
    P --> A
    P --> M
    A --> G
    A --> R
    G -->|the user's token| M
    M --> R
    G -->|messages, no address| L[Language model: Gemini, Groq or Cloudflare]
    R -->|verified TLS| D[(PostgreSQL)]
    O --> D
```

| Part | Technology | What it does |
| --- | --- | --- |
| Website | React, TypeScript, Vite | Chat, live cart, orders and profile |
| REST API | FastAPI | Accounts, profiles, search, cart, orders and chat |
| MCP server | Official Python MCP SDK | Offers the same rules to AI assistants as eight tools |
| Genie | Python, no agent framework | Connects the user, the language model and the MCP tools |
| Database | PostgreSQL 16, SQLAlchemy, Alembic | Users, catalog, carts, confirmations and orders |

## The main idea: the model suggests, code decides

A language model can misunderstand, forget or be manipulated. So it never has the last word on anything that matters.

| Risk | What stops it |
| --- | --- |
| A dish with an allergen, or against the diet | Search, cart and orders check the stored profile in code |
| Ordering without approval | The model can only start a question. Code reads the user's "yes" in a new message |
| An expensive mistake | The budget is enforced, and orders above ₹2,000 need two approvals |
| A limit that is forgotten, such as "within 25 minutes" | The server remembers it, adds it to every search, and checks again before ordering |
| Instructions hidden in the dataset | Restaurant descriptions are never returned. Names are treated as data |
| Invented prices, times or reasons | Answers are compared with the tool results before anyone sees them |
| Ordering twice | Each confirmation works once, and repeating it returns the same order |

## How an order happens

```mermaid
sequenceDiagram
    actor U as User
    participant G as Genie
    participant L as Language model
    participant M as MCP tools
    U->>G: Something spicy under 300, within 30 minutes
    G->>L: Message and tool list
    L->>G: search_restaurants, get_menu, add_to_cart
    G->>M: Same calls, with the user's limits added
    M-->>G: Dishes and cart
    U->>G: Review order
    G->>M: preview_order
    G-->>U: Items, total, address, time. Reply "yes"?
    U->>G: yes
    Note over G: Read by code, not by the model
    G->>M: place_order
    M-->>U: Order placed, then tracked live
```

## The eight MCP tools

`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order` and `cancel_order`. Every request to `/mcp` needs the user's token, and no tool accepts a user ID. Genie uses them through the same address as any other assistant.

## Production

One container answers for the website, the API and the MCP server. The [deployment guide](docs/deployment.md) has the steps for Render and Neon.

- **Image:** `Dockerfile` builds the website with Node, installs the Python packages by checksum, and copies both into a small image. It runs as a user without rights to change files. `.dockerignore` lists what may enter, so secrets and the dataset stay out by default.
- **Start:** `start.sh` first runs `app.db.prepare`, which applies missing migrations under a database lock. If that fails, the server does not start and the hosting service keeps the previous version online. If the database is newer than the app, as after a rollback, it is left alone.
- **HTTPS** ends at the hosting proxy. The connection to the database is encrypted, and its certificate is checked.
- **Client addresses** count for the login limits. `X-Forwarded-For` is believed only from the listed proxies, and read from the right, so that a client cannot invent its address.
- **Browser protection:** a content security policy allows only the website's own files, and no other site can show it in a frame.

## Trade-offs

- **One process only.** Conversations and attempt limits are in memory. This is simple and fast, but a restart forgets open conversations, and a second server would need a shared store such as Redis. Carts, confirmations and orders are in PostgreSQL and survive.
- **Reading limits from words** works for clear English phrases and a few Hindi ones. Unusual wording can be missed.
- **Orders are simulated.** No restaurant or payment provider is connected.

## Quality

Unit, database and browser tests cover the rules above. The [evaluation](backend/evals/README.md) runs all 40 official requests from a new user to the saved order with a real language model.
