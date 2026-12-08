<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="branding/mr-st-makes-logo-white-transparent.png">
    <img src="branding/mr-st-makes-logo-black-transparent.png" alt="Mr. ST Makes" width="320">
  </picture>
</p>

<h3 align="center">Print. Play. Decor.</h3>

<p align="center">
  A 3D-printing business from Kerala: brain-development toys, desk decor and miniatures, gadgets, and lithophane gifts.<br>
  This repository holds the brand, the website, the planning documents and the <b>Ops core</b> that runs the business.
</p>

<p align="center">
  <a href="https://github.com/SreeshanthT/mrstmakes/actions/workflows/backend-tests.yml"><img alt="ci" src="https://github.com/SreeshanthT/mrstmakes/actions/workflows/backend-tests.yml/badge.svg"></a>
  <img alt="Django" src="https://img.shields.io/badge/Django-6-092E20?logo=django&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-ready-4169E1?logo=postgresql&logoColor=white">
  <img alt="status" src="https://img.shields.io/badge/status-phase%201%20build-black">
</p>

---

## What this is

One small custom system, the **Ops core**, tracks what the business makes and sells: print batches, filament, stock lots, orders, shipments and made-to-order lithophanes. The phase-2 online store is our own build as well, starting with lithophanes. Everything else (payments, shipping, marketplaces) is bought or rented and only talks to the Ops core, so stock and orders are never held in two places.

```mermaid
flowchart LR
  subgraph Channels
    AMZ[Amazon India]
    FK[Flipkart]
    WA[WhatsApp orders]
    ST[Own store, phase 2]
  end
  subgraph Ops core
    PROD[Production<br/>batches, spools, printers]
    INV[Inventory<br/>lots and stock ledger]
    SAL[Sales<br/>orders, customers, listings]
    FUL[Fulfilment<br/>shipments, lithophane]
  end
  AMZ --> SAL
  FK --> SAL
  WA --> SAL
  ST --> SAL
  PROD -->|QC-passed units| INV
  SAL -->|reserve| INV
  SAL --> FUL
  FUL -->|label, tracking| SHIP[Shipping aggregator]
```

## Repository map

| Folder | What is in it |
|---|---|
| [`docs/`](docs/README.md) | Architecture plan, tech stack, roles, user flows, database design, API design |
| [`backend/`](backend/README.md) | Django + DRF Ops core: models, migrations, services, API, tests |
| [`admin/`](admin/README.md) | React admin panel for staff (production screens first) |
| [`website/`](website/README.md) | 3D landing page and category explorer |
| [`branding/`](branding/brand-guide.md) | Logos, avatars, banners, colour palette, brand guide |
| `web-shared/` | Code the store and the admin panel share: the honeycomb drawing engine (`honeycomb/cells.ts`, kept in step with the server engine by the store's parity tests; #367). No npm imports: each app decodes PNGs itself |
| [`scripts/`](scripts) | CI entry point and helper scripts |

## Documents

1. [System architecture plan](docs/01-system-architecture-plan.md): goal, phases, compliance, open decisions
2. [Tech stack](docs/02-tech-stack.md)
3. [Roles and access](docs/03-roles-and-access.md)
4. [User flows](docs/04-user-flows.md)
5. [Database design](docs/05-database-design.md)
6. [API design](docs/06-api-design.md)

## Roadmap

| Phase | Goal |
|---|---|
| 1 | Ops core, Amazon and Flipkart orders, lithophane orders through WhatsApp |
| 2 | Own online store (own build, lithophanes first: 3D preview, sliced price, Razorpay) |
| 3 | Automation (n8n) and AI chatbot |
| 4 | Call assistant |

A BIS licence question for kids' toys gates the toy range; desk decor, gadgets and lithophanes can start first. Details in the plan.

## Run the backend

```bash
cd backend
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py create_roles
python manage.py runserver
python manage.py test --parallel auto
```

## Run the admin panel

Needs Node 22 or newer. Start the backend first; the panel's dev server forwards `/api` to it.

```bash
cd admin
npm ci
npm run dev        # http://localhost:5173
npm test
```

## Run everything with Docker

[docker-compose.yml](docker-compose.yml) runs the whole stack on one machine: PostgreSQL, Redis, the API (gunicorn), the Celery worker and scheduler, the slicer worker (OrcaSlicer), the honeycomb worker (photo cut-out and STL build), and nginx serving the website, the admin panel and the store. Needs Docker with Compose v2.17 or newer.

```bash
cp .env.example .env            # optional: every setting has a local default
docker compose up -d --build    # first build takes a few minutes (Node builds, OrcaSlicer and cut-out model downloads)
docker compose exec api python manage.py createsuperuser
docker compose exec api python manage.py create_bridge shop-pc   # token for the printer bridge
```

| Address | What |
|---|---|
| http://localhost:8080 | Website and lithophane page |
| http://localhost:8081 | Admin panel; Django admin at `/admin/` |
| http://localhost:8082 | Store |

- Each address also serves the API at `/api/v1`. Run the printer bridge on the host with `api_url = "http://127.0.0.1:8081/api/v1"`.
- The stack has its own database and file store (Docker volumes `pgdata` and `media`). It does not use `backend/db.sqlite3` or `backend/media/`.
- `DJANGO_DEBUG=1` (the default) uses the fake payment gateway, the fake carrier and the fake Turnstile token, and prints emails to the log (`docker compose logs worker`). Change the ports and secrets in `.env`. Leave `VITE_TURNSTILE_SITEKEY` and `TURNSTILE_SECRET` empty locally: the store then sends the development token, which the API accepts only with `TURNSTILE_ALLOW_FAKE` (on by default with `DJANGO_DEBUG`) and no secret. A live API refuses it and logs that the store was built without `VITE_TURNSTILE_SITEKEY`. To try the real widget, use Cloudflare's test keys (site key `1x00000000000000000000AA`, secret `1x0000000000000000000000000000000AA`) and rebuild `web`.
- The site sends `Cache-Control: no-cache` on `index.html` and the website's files, so a rebuild shows at once; the hashed `/assets/` are cached for a year.
- `migrate` runs at every start, before the API and the workers.
- Honeycomb photos are prepared and built by the `honeycomb` service (`docker compose logs honeycomb`). It needs about 1 GB of RAM; without it, honeycomb quotes stay at "preparing".
- `docker compose down` stops everything; `docker compose down -v` also deletes the data.

## Working in this repo

- Branch from `dev`, open a pull request to `dev`; `scripts/ci.sh` checks the backend and the admin panel on every push.
- Business rules live in each app's `services.py`; views stay thin. See [API design](docs/06-api-design.md).
- Stock changes only through `apps/inventory/services.py`.

## Licence

All rights reserved by Mr. ST Makes. No open-source licence has been chosen yet.
