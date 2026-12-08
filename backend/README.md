# Mr. ST Makes: backend (Ops core)

Django + Django REST Framework. Layout and rules: see `docs/06-api-design.md`; tables: `docs/05-database-design.md`.

## Run

```
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements-honeycomb.txt          # honeycomb engine (photo cut-out, STL build); CI installs it
python manage.py migrate
python manage.py create_roles
python manage.py createsuperuser                   # superuser counts as Owner
python manage.py runserver
python manage.py test --parallel auto        # one process per core; DJANGO_TEST_PROCESSES=1 for one by one
```

SQLite is used unless `POSTGRES_DB` is set (also `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`).
CI runs the suite on PostgreSQL 16 (a service container in `.github/workflows/backend-tests.yml`), because SQLite ignores `select_for_update` and some constraints. To do the same locally:

```
docker run -d --name mst-pg -e POSTGRES_DB=mstmakes -e POSTGRES_USER=mstmakes -e POSTGRES_PASSWORD=pw -p 5432:5432 postgres:16
POSTGRES_DB=mstmakes POSTGRES_USER=mstmakes POSTGRES_PASSWORD=pw ./scripts/ci.sh
```

`scripts/ci.sh` prints the database backend it is using (`postgresql` or `sqlite`) at the start.
Files (STL models, lithophane photos and previews, labels) go through `apps/core/storage.py`; the database keeps only keys.
Without `AWS_STORAGE_BUCKET` they are written under `MEDIA_ROOT` (default `backend/media/`), which is enough for development and tests.
For S3 set:

| Variable | Meaning |
|---|---|
| `AWS_STORAGE_BUCKET` | Bucket name; setting it switches storage to S3 |
| `AWS_REGION` | Default `ap-south-1` (Mumbai) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Keys of an IAM user limited to this bucket (leave empty to use an instance role) |
| `AWS_S3_ENDPOINT_URL` | Optional, for an S3-compatible store |
| `STORAGE_LINK_SECONDS` | Lifetime of upload and download links, default 600 (10 minutes) |
| `MEDIA_ROOT`, `MEDIA_URL` | Local storage folder and link prefix |
| `STATIC_ROOT` | Where `collectstatic` puts the Django admin's CSS and JS (default `backend/staticfiles/`) |

The public store API (`apps/store`, docs/06 "Public store API") needs:

| Variable | Meaning |
|---|---|
| `STORE_ALLOWED_ORIGINS` | Comma-separated origins allowed to call `/api/v1/store/` from a browser (CORS): the store frontend and every origin the website is served from (its lithophane page reads sizes and designs), e.g. `https://store.mrstmakes.com,https://mrstmakes.com,https://www.mrstmakes.com`. Customer accounts (#337) sign in with a cookie the API sets (`SameSite=Lax`, `Secure`), so the store and the API must be on the **same site** (e.g. `store.mrstmakes.com` and `api.mrstmakes.com`) and served over HTTPS; the sign-in code email needs the same mail settings as the order emails |
| `TURNSTILE_SECRET` | Cloudflare Turnstile secret key; without it quote and order creation is refused |
| `TURNSTILE_ALLOW_FAKE` | `1` accepts the token `test-pass` (default on with `DJANGO_DEBUG`), only while `TURNSTILE_SECRET` is empty |
| `TRUSTED_PROXY_COUNT` | How many proxies in front (nginx, a load balancer) append to `X-Forwarded-For`; default 0 uses `REMOTE_ADDR`. The throttle and the Turnstile check identify the client by it, never by a header the client chose |
| `CACHE_REDIS_URL` | Redis for Django's cache, e.g. `redis://localhost:6379/1`. **Needed in production**: throttle counters live in the cache, so without it each web worker counts on its own and a restart resets the limits |
| `STORE_THROTTLE_READ`, `_ESTIMATE`, `_QUOTE`, `_QUOTE_SUBMIT`, `_ORDER` | Per-IP limits, default `120/min`, `60/min`, `20/hour`, `60/hour`, `20/hour` |

**Honeycomb worker.** Three tasks are routed to their own `honeycomb` queue, so they run only where `requirements-honeycomb.txt` is installed (about 1 GB of RAM): `apps.honeycomb.tasks.prepare_photo` (the person cut-out: rembg and its `u2net_human_seg` model), `build_quote` and `build_unit` (the STL parts: shapely, manifold3d, trimesh). The `honeycomb` target of this folder's Dockerfile is that worker ready to run, with the model baked in (`docker build --target honeycomb backend/`); `docker-compose.yml` starts it as the `honeycomb` service (`celery -A mstmakes worker -Q honeycomb --concurrency 1 -l info`). The parts are sliced on the `slicer` queue (`slice_quote_parts`). `HONEYCOMB_QUOTE_KEEP_HOURS` (default 48) is how long a quote never ordered keeps its photo and files.

**Slicer worker.** Quote slicing (`apps.store.tasks.slice_quote`) is routed to its own `slicer` queue, so it runs only on a worker that has the slicer and up to 3 GB of RAM: in the slicer image (slicer/README.md), start `celery -A mstmakes worker -Q slicer --concurrency 1 -l info` with `SLICER_BIN=/opt/orca/AppRun`. The default worker (`celery -A mstmakes worker -l info`) leaves that queue alone. The slicer image's `worker` target is this worker ready to run (`docker build --build-context backend=backend --target worker slicer/`); `docker-compose.yml` starts it as the `slicer` service. Without a broker the slice runs inline, as every task does.

Store quotes are sliced with a Bambu-family slicer CLI (`apps/production/slicer.py`; set-up and measurements in [slicer/README.md](../slicer/README.md)). The slicer settings come from the versioned slicer profiles in the database (`apps/production/profiles.py`, docs/05 "Slicer profiles"), not from files:

| Variable | Meaning |
|---|---|
| `SLICER_BIN` | Path of the OrcaSlicer or Bambu Studio executable (in the slicer image `/opt/orca/AppRun`). Empty: slicing fails with a clear reason |
| `SLICER_SYSTEM_PRESETS_DIR` | The slicer's BBL system presets, which an imported Bambu Studio preset inherits from; default `/opt/orca/resources/profiles/BBL` (the slicer image) |
| `SLICER_TIMEOUT_SECONDS` | Longest a slice may run, default 600 (a 200×250 mm panel takes about 4–5 min) |

The store's browser uploads quote photos straight to the bucket, and the honeycomb page downloads its prepared photo from it with `fetch`. So the bucket needs a CORS rule allowing `PUT` (with the `Content-Type` header) **and `GET`** from the store's origins, the same ones as `STORE_ALLOWED_ORIGINS`. Without it the browser blocks the upload, or the honeycomb page cannot read the prepared photo. **The admin panel's origin needs `GET` too** (#368): a ready-made design's Tune panel reads its prepared image with `fetch` to draw the preview.

Without a bucket, upload and download links point at `MEDIA_URL/<key>?token=...` on this server. The token is signed, names the key, the method (GET or PUT) and the upload Content-Type, and expires like a presigned URL. An upload may be up to 20 MB (`MAX_UPLOAD_BYTES` in `apps/core/file_views.py`); larger ones get 413 `file_too_large`, and a PUT without a Content-Length gets 411 `length_required`.

Customer emails (order confirmations) use Django's mail settings:

| Variable | Meaning |
|---|---|
| `EMAIL_BACKEND` | Default: the console backend with `DJANGO_DEBUG` (mails are printed), SMTP otherwise |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` | The SMTP server (port 587 with TLS by default), e.g. a transactional mail service. **Needed in production**: the default `localhost` fails every send |
| `EMAIL_TIMEOUT` | Seconds before a send gives up (default 10); the task then retries |
| `DEFAULT_FROM_EMAIL` | The sender, e.g. `Mr. ST Makes <orders@mrstmakes.com>`. **Set it in production** (the default `orders@localhost` is refused or lands in spam) |
| `STORE_PUBLIC_URL` | The store frontend's address for links in emails, e.g. `https://store.mrstmakes.com`. Default `http://localhost:5174` with `DJANGO_DEBUG` only; **without it in production no confirmation is sent** and the Owner is alerted |

The confirmation is sent by the worker (`apps.store.tasks.send_order_confirmation`) after a website order is paid, and the "order received" email (`send_order_received`: how to pay on WhatsApp or Instagram) after an offline order is placed; a failure is retried after 1, 5 and 15 minutes, then the Owner is alerted. Without a broker (tasks run inline) a failure alerts at once; nothing about the email can fail the payment webhook.

Online payments go through `apps/sales/payments/`: `PAYMENT_GATEWAY` picks the client (default `fake`, which takes no money; `razorpay` in production), with `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` (API keys, Razorpay dashboard → Settings → API keys) and `RAZORPAY_WEBHOOK_SECRET` (the secret typed in when adding the webhook). `PAYMENT_FAKE_FAIL=1` makes the fake gateway fail so the 502 `payment_unavailable` path can be tried. The fake gateway is refused when `DJANGO_DEBUG=0` unless `PAYMENT_ALLOW_FAKE=1`. Only gateway ids are stored, never card or UPI details.

Shipping goes through `apps/fulfilment/carriers/`: `SHIPPING_CARRIER` picks the aggregator client (default `fake`, which needs no account), `SHIPPING_WEBHOOK_SECRET` verifies tracking webhooks, and `SHIPPING_FAKE_FAIL=1` makes the fake carrier fail so the 502 path can be tried. The fake carrier is refused when `DJANGO_DEBUG=0` unless `SHIPPING_ALLOW_FAKE=1`, so production cannot silently book fake labels or accept webhooks signed with the development secret.

Background jobs use Celery with Redis. Without `CELERY_BROKER_URL` every task runs inline (tests, CI, plain `runserver`). With Redis:

```
export CELERY_BROKER_URL=redis://localhost:6379/0
celery -A mstmakes worker -l info      # runs queued tasks (applying webhooks, ...)
celery -A mstmakes beat -l info        # runs the schedule in CELERY_BEAT_SCHEDULE (times in IST)
```

Nightly and daily jobs: `retry_failed_sync_events` (02:00; retries `failed` events and `received` ones older than 15 minutes, then logs an "Owner alert" at ERROR on `apps.core.alerts` for any still failing) and `purge_idempotency_keys` (03:30). Logs go to the console of the web server and the worker (`APP_LOG_LEVEL`, default INFO). With `DJANGO_DEBUG=0` and no broker an Owner alert is logged at start-up, because webhooks would then be applied inside the request; set `CELERY_ALLOW_EAGER=1` to accept that.

Printer bridge: `python manage.py create_bridge shop-pc` prints the bridge's token once (`--rotate` for a new one, which keeps the bridge active or inactive as it was; `--deactivate` and `--activate` switch it off and on). Printer access codes are encrypted with `PRINTER_CODE_KEY` (a Fernet key; without it one is derived from `DJANGO_SECRET_KEY`). Changing the key means entering the codes again. `PRINTER_ONLINE_SECONDS` (default 60) is how long a printer counts as online after its last report.

Add a staff user to one of the groups Owner, Production Manager, Packing, Support in `/admin/` to give them a role. Roles are groups of Django permissions (docs/03): the Owner can tick or untick a group's permissions in `/admin/`, and `python manage.py create_roles --reset` puts the default sets back. `create_roles` without `--reset` only creates missing groups.

## What is in this skeleton

- All tables from the database design, with check and unique constraints, and migrations.
- Services with the rules: batch plan, start, finish, QC, cancel; stock receive, reserve, release, ship out, return, adjust, ledger check.
- API: login, logout, me; products, printers, spools; batches with start, finish, qc, cancel, cost; stock, lots, movements, adjust.
- Permission check on every endpoint (`perms_by_action`, Django `has_perm`, deny by default) and the shared error shape.
- 21 tests (services and HTTP).

## Not built yet

- Orders, customers, channels, listings, shipments and lithophane endpoints (models exist; services and views come next).
- Webhooks, settings endpoint, dashboard.
