# Mr. ST Makes: tech stack

Nov 9, 2026 · Live version: https://claude.ai/artifact/KF8YmTHsVef4db3i4kJuAN

Detail page for the [system architecture plan](01-system-architecture-plan.md). This is a recommendation to confirm, not a final decision.

## Recommendation: a modular monolith

Start with one Django app split into clean modules, not microservices. For a one-person business, separate services mean harder deployment and debugging with no size benefit to pay for it. Clean module boundaries let us pull one part out later, for example marketplace sync, if it ever needs to run on its own.

## Stack

| Layer | Choice | Why |
| --- | --- | --- |
| Backend | Django and Django REST Framework | Your daily stack; groups and permissions are built in |
| Database | PostgreSQL | Relational data fits batches, lots and orders |
| Admin panel | React (Vite, TypeScript) in `admin/` | Dashboard, batch screens, order list |
| Background jobs | Celery with Redis | Marketplace sync, tracking updates, notifications |
| Files | S3 | Lithophane photos, STL files, labels |
| Hosting | AWS | You already know it; a simple VPS is the cheaper alternative |

## Modules inside the one Django project

- **Production:** batch planning, print start and end, QC counts.
- **Printers:** one record per printer; each print run links to the printer that made it.
- **Inventory:** filament spools, stock lots, reserved and available stock.
- **Orders:** one list across website, Amazon and Flipkart.
- **Shipments:** labels, tracking events, returns.
- **Lithophane:** photo requests, previews, approvals, per-unit tracking.
- **Channels:** stock and order sync with the store and marketplaces.
- **Honeycomb wall art** (P2.10, `apps.honeycomb`): frame sizes, quotes and units, and the engine that turns a portrait into a printable lattice ([honeycomb.md](honeycomb.md)). The engine needs opencv, rembg with onnxruntime (cutting the person out), shapely, trimesh and manifold3d (building the STL parts), listed in `backend/requirements-honeycomb.txt`. They run only on a honeycomb worker: the `honeycomb` target of `backend/Dockerfile`, with the `u2net_human_seg` model baked in, run as the `honeycomb` service in `docker-compose.yml` (the `honeycomb` queue, one task at a time, about 1 GB of RAM). The API needs only numpy and PIL to size frames and check settings.

## Store: own build (decided Nov 30, 2026)

The phase-2 store is our own build and starts with lithophanes (docs/01, "Store: two options"). It is an eighth module: orders land in the Ops core directly.

| Part | Choice | Why |
| --- | --- | --- |
| Store frontend | `store/`: React (Vite, TypeScript) with three.js | Same tooling as `admin/`; three.js draws the live lithophane preview and its "light on" view |
| Store backend | A `store` Django app with public endpoints | A thin public layer; rules stay in the other apps' services |
| Model maths | numpy, Pillow, numpy-stl | Builds the lithophane heightmap and STL on the server, matching the preview |
| Slicer | OrcaSlicer CLI in a Docker image, with our A1, PLA and lithophane profiles | Gives the real print time and grams for the quote; the sliced `.3mf` can go straight to the printer |
| Payments | Razorpay (UPI, cards, netbanking), signed webhook | Card details never touch our system. Client in `backend/apps/sales/payments/` (Orders API over HTTPS, HMAC-SHA256 webhook and checkout signatures); a fake gateway for development. Env: `PAYMENT_GATEWAY`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (backend/README.md) |
| Bot check | Cloudflare Turnstile on quote and order creation | Slicing costs CPU, so anonymous callers are rate-limited and checked |

- **Pricing:** the browser shows an instant estimate (the server prices the model's volume with a fitted formula), then the worker slices the real model and fixes the final price before payment.
- **Sizes and designs:** stored as data and managed in the admin panel, so a new size or ready-made design needs no code.
- **Later in phase 2:** a product list and cart for the other categories, GST invoices, refunds through the API. Refunds are done in the Razorpay dashboard until then.
- The slicer runs in its own Celery worker (a `slicer` queue, one slice at a time), which needs up to about 3 GB of RAM per slice; this feeds the hosting choice. Measurements and the CLI setup: [slicer/README.md](../slicer/README.md).
- The 3D landing page stays as the brand page. A static lithophane landing page (`website/lithophane/`) links to the store.

## Repositories and running parts

Running parts: the Django backend, the React admin panel (`admin/`, dev port 5173), the customer store frontend (`store/`, dev port 5174, see [store/README.md](../store/README.md)) and the 3D landing page. PostgreSQL, Redis and the Celery worker run alongside as services, not as code we write.

- **Recommendation:** one monorepo with a folder each for backend, admin, store and landing page, plus `web-shared/` for browser code both apps use (the honeycomb drawing engine, #367; plain TypeScript with no npm imports, imported by relative path). One change can touch backend and frontend together, with one CI pipeline and one history. It can be split later if the team grows.
- **Alternative:** two repositories, one for the backend and one for the frontends.

## Printer bridge

The Bambu Lab printers report their state only on the shop's local network. A small program of our own, the **printer bridge** (`printer-bridge/`, Python), runs on a PC or Raspberry Pi on that network and connects them to the Ops core:

```
printers (LAN, MQTT over TLS)  <--  printer bridge (shop PC)  -->  Ops core API (HTTPS, outbound only)
```

- The bridge reads its printer list (IP, serial, access code) from `GET /bridge/printers/` and posts each printer's state to `POST /bridge/status/` (docs/06 "Printer bridge").
- All connections start from the shop, so no port is opened on the shop router, and it works the same when the Ops core moves to hosting.
- The bridge signs in with its own token (`manage.py create_bridge`), which works on the bridge endpoints only. Only its hash is stored.
- Printer access codes are stored encrypted (`PRINTER_CODE_KEY`) and are sent only to the bridge.
- It reads only: state, job, progress, temperatures and errors over MQTT, and the slicer's time and filament estimate from the job's `.3mf` over FTPS. It never controls a printer. Setup, printer settings (LAN mode, Developer mode) and running it as a service: [printer-bridge/README.md](../printer-bridge/README.md).

## CI and source hosting (decided)

Use GitHub with GitHub Actions for now. Moving to GitLab later is possible: code and commit history move as they are, and only the CI files need rewriting.

- Keep the real work (run tests, build Docker images, deploy) in script files in the repo, and let the CI file only call those scripts. The scripts then survive a platform change.
- One pipeline for the monorepo, running only the parts that changed (backend, admin, store, landing page), which keeps CI minutes low.
- If free minutes run short, a small machine of our own can run the jobs as a self-hosted runner, at the cost of setting it up and looking after it.
- Current free-tier limits of GitHub and GitLab were not checked; both change them from time to time.

## Later, not now

- Automatic print status from Bambu Lab A1 printers over the network, as a small separate worker. Details are in the architecture plan.
- Moving marketplace sync into its own service only if load or release pace demands it.

## Open questions

- [ ] AWS or a simple VPS for hosting? The host must also run Redis, the Celery worker, the slicer image (up to about 3 GB of RAM per slice, see slicer/README.md) and the honeycomb worker (about 1 GB).
- [x] Admin panel: React from the start (decided Nov 24, 2026), in `admin/` with Vite and TypeScript, starting with the production screens. Django admin stays as a back office for superusers. In development Vite forwards `/api` to Django; how the built panel is served in production is decided with hosting.
