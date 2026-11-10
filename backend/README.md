# Mr. ST Makes: backend (Ops core)

Django + Django REST Framework. Layout and rules: see `docs/06-api-design.md`; tables: `docs/05-database-design.md`.

## Run

```
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py create_roles
python manage.py createsuperuser                   # superuser counts as Owner
python manage.py runserver
python manage.py test
```

SQLite is used unless `POSTGRES_DB` is set (also `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`).
Add a staff user to one of the groups Owner, Production, Packing, Support in `/admin/` to give them a role.

## What is in this skeleton

- All tables from the database design, with check and unique constraints, and migrations.
- Services with the rules: batch plan, start, finish, QC, cancel; stock receive, reserve, release, ship out, return, adjust, ledger check.
- API: login, logout, me; products, printers, spools; batches with start, finish, qc, cancel, cost; stock, lots, movements, adjust.
- Role check on every endpoint (deny by default) and the shared error shape.
- 21 tests (services and HTTP).

## Not built yet

- Orders, customers, channels, listings, shipments and lithophane endpoints (models exist; services and views come next).
- Idempotency-Key handling, webhooks, S3 upload links, Celery, settings endpoint, dashboard.
- Per-day batch number is not safe against two batches planned at the same instant; add a retry on the unique batch number when more than one person plans batches.
