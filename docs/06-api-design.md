# Mr. ST Makes: API design

Detail page for the system architecture plan, on top of the database design (`05-database-design.md`). It lists what the Ops core exposes over HTTP and where each business rule lives in the code. Names and paths are proposals to confirm before the admin screens are built.

Live copy: https://claude.ai/artifact/DBfaGovQ5P1iR7pPut3ngh

## Conventions

- **Style:** JSON over HTTPS, built with Django REST Framework. Resources are plural nouns (`/orders/`); things that are not plain create or update are actions on a resource (`POST /batches/{id}/close/`).
- **Base path and version:** `/api/v1/`. A breaking change gets `/api/v2/`; adding fields is not breaking.
- **Auth:** staff send `Authorization: Token <key>` from the login endpoint. Each endpoint declares the Django permission each action needs (`perms_by_action`) and checks `user.has_perm`; roles are groups holding permissions (see `03-roles-and-access.md`). Login and `/me/` return `role` (display only: "Owner" for a superuser, else the group) and `permissions` (sorted `app_label.codename` list). Integrations (marketplace sync, aggregator webhooks) use their own service tokens or signed webhooks, never a staff login.
- **Money and time:** money is a string with two decimals (`"149.00"`) so it never turns into a float; times are ISO 8601 in UTC.
- **Lists:** page-number pagination (`?page=2`, 25 per page), `?search=`, `?ordering=` and simple filters such as `?status=printing`.
- **Errors:** one shape for every failure, with a stable `code` the admin can show in the right language:

```
{ "error": { "code": "insufficient_stock", "message": "Only 3 available", "fields": {} } }
```

| Status | When |
|---|---|
| 400 | Validation failed; `fields` lists the bad inputs |
| 401 / 403 | Not logged in / role not allowed |
| 404 | Not found, or soft-deleted |
| 409 | Business rule refused it, for example stock, wrong status |

- **Retries:** action endpoints that create something (reserve, create shipment) accept an `Idempotency-Key` header; the same key within 24 hours returns the first result instead of doing it twice. The replay carries the header `Idempotent-Replayed: true`; the same key with a different request gets 409 `idempotency_key_reused`; a retry while the first call is still running gets 409 `idempotency_key_in_progress` (retry shortly); error responses are not stored, so a failed call can be retried with the same key. Imports from outside are deduplicated by `sync_event` (source and external id).
- **No stock writes through plain updates:** `PATCH` on a lot or order status is not offered. Stock and statuses change only through the actions below, so the ledger and audit log are always written.

## Endpoints

Each endpoint needs the Django permission shown (`app_label.codename`; "view" is for GET, "create" POST, "edit" PATCH). A user without it gets 403; a superuser has every permission. Which role holds which permission by default is in `03-roles-and-access.md`. `core.view_costs` also decides whether cost fields appear in other answers.

**Account**

| Method and path | What it does | Permission |
|---|---|---|
| POST `/auth/login/` | Username and password in, token out | none (signs in) |
| POST `/auth/logout/` | Deletes the token | signed in |
| GET `/me/` | Current user and role | signed in |

**Catalog and printers**

| Method and path | What it does | Permission |
|---|---|---|
| GET, POST `/products/`; GET, PATCH `/products/{id}/` | Product list, create, edit; no delete, set `active` false. Ready-made designs (P2.6): `is_design`, `store_published`, `store_description` and read-only `design_image_url` (a short-lived link, null without artwork; the key is never returned). 400 `design_not_lithophane` when a design is not a unit-tracked lithophane (also when such a product would move away from it), 400 `publish_needs_design` when a non-design is published, 400 `publish_needs_image` when a design without artwork is published. A product that stops being a design loses its artwork (deleted after commit). Keys never appear as fields (only inside signed links) | `catalog.view_product`; create `add_product`; edit `change_product` |
| POST `/products/{id}/design-image/`, then POST `/products/{id}/design-image/confirm/` | New artwork for a design, in two steps so the image shown never breaks. Step 1, body `{"content_type"}` (`image/jpeg`, `image/png`, `image/webp`; else 400): a fresh key is held as pending and the answer is the product plus `upload_url` (PUT the file there with the same `Content-Type`, lifetime `STORAGE_LINK_SECONDS`); the current image stays; an earlier pending upload is dropped. 409 `not_a_design` unless `is_design`. Step 2: the uploaded file becomes the image and the old one is deleted after commit; 409 `no_pending_image` without step 1, 409 `image_missing` while the file has not arrived. Each step writes an audit row with the old and new keys | `catalog.change_product` |
| POST `/products/{id}/slice-design/` | Slice the design's artwork at every active lithophane size on the slicer worker (the customer quote pipeline: centre-cropped to the size, the size's thickness, `slice_stl`, `quote_price`). Answers **202** with the slices; a size sliced before is sliced again and keeps its price override. Only the latest request's result is saved (a run of an older request drops its file), and confirming new artwork slices the design again by itself. 409 `not_a_design`, `design_image_missing`, `no_active_sizes` | `catalog.change_product` |
| GET, PATCH `/products/{id}/design-slices/` | GET: the design's slices `{id, size: {id, name, active}, status, suggested_price, price_override, price, sliced_3mf_url, failure_reason, updated_at}`, plus `grams` and `minutes` with `core.view_costs`; `failure_reason` is the real reason only with `catalog.change_product` (else "Could not be sliced."). Reading the list fails slices stuck on the worker (30 minutes running, 6 hours queued) with an Owner alert. PATCH `{"slice", "price_override"}`: the Owner's own price (at least 1), or null for the suggested one; 404 for a slice of another product; audited. Putting a design on sale (`store_published` false → true) needs a `ready` slice of an active size: 409 `design_not_sliced`; a published design being sliced again stays editable | GET `catalog.view_product`; PATCH `catalog.change_product` |
| GET, POST `/printers/`; GET, PATCH `/printers/{id}/` | Printers and their status. Connection fields `connection` (`none` or `bambu_lan`, which needs `host` and `serial_no`), `host`, write-only `access_code` (8 letters or digits; `""` clears it) and read-only `access_code_set`. `live` is `null` or the latest bridge report: `online` (a report in the last 60 s), `last_seen`, `reported_at`, `state`, `job_name`, `job_file`, `progress_pct`, `layer`, `total_layers`, `remaining_min`, `nozzle_temp`, `bed_temp`, `error_code`, `estimate_minutes`, `estimate_grams`, and from P1.8 `objects` (the plate's objects; `null` until the bridge has read the sliced file, `[]` when it lists none) and `skipped_objects`. The wear fields (`purchase_cost`, `resale_value`, `parts_budget`, `life_hours`) are returned only with `core.view_costs`; 400 when `life_hours` is 0 or the resale value is above the price plus the parts budget | `catalog.view_printer`; create `add_printer`; edit `change_printer` |
| GET, POST `/spools/`; GET, PATCH `/spools/{id}/` | Filament spools | `catalog.view_filamentspool`; create `add_filamentspool`; edit `change_filamentspool` |

**Production**

| Method and path | What it does | Permission |
|---|---|---|
| GET, POST `/batches/`; GET `/batches/{id}/` | Plan a batch; the server issues the batch number. For a lithophane product send `lithophane_units` (ids) instead of `qty_planned`: each unit must be `approved` (or `rejected`, to reprint), of this product, of an active order, and not in another open batch (409 `lithophane_not_approved`, `unit_product_mismatch`, `order_not_active`, `unit_in_other_batch`, `qty_mismatch`, `batch_no_unavailable` (retry); 400 `units_required`, `units_not_allowed`, `duplicate_unit`, `unit_not_found`, `qty_required`). The first run moves the units to `printing` (409 `order_not_active` if an order was cancelled meanwhile); cancel puts them back to `approved`. An order whose units are on an open batch cannot be cancelled until that batch is | `production.view_printbatch`; plan `add_printbatch` |
| POST `/batches/{id}/qc/` | A lithophane batch only, checked unit by unit: `rejected_units` (ids; empty means all passed). Passed units become `qc_done`, the rest `rejected`, the counts follow, **no stock lot is created** (the answer's `lot` is null), and the orders move to `ready` when all their units passed. Needs the batch `in_progress` with a printed run and nothing printing or waiting; its runs become `qc_done` and the batch `closed`. Errors: 409 `close_required` (not a lithophane batch: use `/close/`), `wrong_status`, `runs_open`, `nothing_printed`; 400 `unit_not_in_batch`, `unit_qc_required` (counts sent: lithophanes are checked per unit) | `production.qc_printbatch` |
| POST `/batches/{id}/cancel/` | Cancel before QC. From P1.8 only while no run is printing, printed or QC'd (409 `has_runs`; close the batch instead); its printers are unassigned | `production.run_printbatch` |

**Parts, print runs and batch close (P1.8)**

Every print is a run of a batch (docs/04 "Staff: batch to shipment"); the batch-level start, finish and count QC were retired in #119. A lithophane batch closes with `/batches/{id}/qc/` and `rejected_units`.

| Method and path | What it does | Permission |
|---|---|---|
| GET, POST `/products/{id}/parts/`; PATCH `/parts/{id}/` | A product's parts: `name`, `qty_per_product`, `weight_g`, `active`. No delete: a part used on a run is deactivated. 400 `parts_not_allowed` for a unit-tracked product; 400 for a duplicate name (any case) | `catalog.view_productpart`; create `add_productpart`; edit `change_productpart` |
| GET, POST `/parts/{id}/aliases/`; DELETE `/aliases/{id}/` | Remembered object names for a part | as above (DELETE `change_productpart`) |
| GET, POST `/lithophane-sizes/`; GET, PATCH `/lithophane-sizes/{id}/` | The flat lithophane sizes the store offers (P2.2): `name`, `width_mm`, `height_mm`, read-only `orientation` (from the sizes), `min_thickness_mm`, `max_thickness_mm`, `border_mm`, `addon_name`, `addon_price`, `product` (a unit-tracked lithophane product; `product_sku` read-only), `active`, `sort_order`. Sorted by `sort_order`. No delete: a size is made inactive. 400 `validation_error` naming the field (a side over 256 mm, min ≥ max thickness, a border that leaves no picture, a negative add-on, a product that is not a unit-tracked lithophane); 400 `duplicate_name` (any case). A product that sizes use cannot change its category or tracking level (`PATCH /products/{id}/`: 400 `product_has_sizes`). Each size also carries `last_test`: its latest test slice (below) as `{token, status, est_price, final_grams, final_minutes, final_price, sliced_3mf_url (5 minutes), failure_reason, created_at}`, plus `price_steps` (the price breakdown) only with `core.view_costs` and only while today's settings still give the stored price; null before the first test. A test that never ran ends `failed` by the same rules as a customer quote. A test quote's token answers 404 on every customer endpoint | `catalog.view_lithophanesize`; create `add_lithophanesize`; edit `change_lithophanesize` |
| POST `/lithophane-sizes/{id}/test-slice/` | Slices the bundled sample photo (`apps/store/fixtures/sample.jpg`) at this size through the same pipeline as a customer quote (a staff-only quote marked `is_test`, no customer data), so the price can be checked before the size is active. Answer **202** `{"token", "status": "slicing"}`; the result appears in the size's `last_test` | `catalog.change_lithophanesize` |
| GET, POST `/slicer-profiles/`; GET, PATCH `/slicer-profiles/{id}/` | Versioned slicer presets (P2.9, docs/05 "Slicer profiles"): `name`, `kind` (`machine`/`process`/`filament`), `base_preset` (a bundled file of the same kind), `active`, `current` (`number`, `overrides`, `note`, `created_by`, `created_at`). POST takes `name`, `kind`, `base_preset`, `overrides`, `note` and saves version 1. PATCH takes `name`, `active`, `overrides`, `note`: new `overrides` **replace** the previous set and save the next version (the same set saves nothing); a name or active change saves no version. A profile lithophanes are sliced with cannot be renamed or made inactive (409 `profile_in_use`); names are unique in any case. Overrides: every key must be in the base preset and not a metadata key (`name`, `inherits`, `compatible_printers`, …); values follow the base's form (a percent stays a percent, a number a number; a list setting takes a list of the same length or one value, repeated) and the curated settings have ranges and choices; 400 `validation_error` with `fields.overrides.<key>`. No PUT or DELETE (405) | `production.view_slicerprofile` (GET), `add_slicerprofile` (POST), `change_slicerprofile` (PATCH) |
| GET `/slicer-profiles/{id}/versions/`; GET `/slicer-profiles/{id}/settings/` | Every version, newest first (without settings); the current version's merged settings, for the Advanced box | `production.view_slicerprofile` |
| GET `/slicer-profiles/fields/` | `curated`: per kind, the common settings with `label`, `type` (`number`, `int`, `percent`, `choice`, `bool`), `min`/`max`, `unit`, `choices`; `base_presets`: `[{"file", "kind", "name"}]` | `production.view_slicerprofile` |
| POST `/slicer-profiles/import/`; GET `/slicer-profile-imports/{id}/` | Import a Bambu Studio user preset: `name`, `kind` (`process` or `filament`), `preset` (the exported `.json` as an object, up to 1 MB). Answer **202** with the import (`status` `pending`); the slicer worker resolves its `inherits` chain against the slicer's system presets (`SLICER_SYSTEM_PRESETS_DIR`), keeps what differs from the bundled base preset of that kind as the overrides (checked as above) and makes the profile at version 1. Poll for `status` `done` (`profile`; `dropped_keys`: `[{"key", "reason"}]` for settings the base has not or values refused, left out of the profile) or `failed` (`failure_reason`: an unknown parent preset, the system presets missing on the worker, an unexpected error). It never stays `pending` after the worker ran. A taken name answers 400 at once | `production.add_slicerprofile` |
| POST `/batches/` | Plan a batch: `product`, `qty_planned` (the target). Number `MSM-YYYYMMDD-NN` (the day's highest + 1; older `-P<id>-NN` numbers are counted apart). Batch answers carry `assignments` and `runs` (each with its `lines` (with `part_name`) and `usages`; cost fields and `tariff` only with `core.view_costs`) | `production.add_printbatch` |
| POST `/batches/{id}/assign-printer/` | Body `printer`, `spools: [{"slot": "1", "spool": <id>}]`. Moves the printer from any other batch. 409 `printer_busy` (printing a run of another batch), `printer_unavailable` (inactive or in maintenance), `wrong_status` (batch closed or cancelled) | `production.run_printbatch` |
| POST `/printers/{id}/unassign/` | The printer works for no batch. Batch answers list `assignments` (`printer`, `printer_code`, `slot_spools`, `assigned_at`); printer answers carry `assignment` (`batch`, `batch_no`) or null | `production.run_printbatch` |
| GET `/runs/?batch=&printer=&status=`; GET `/runs/{id}/` | Print runs with their lines; cost fields only with `core.view_costs` | `production.view_printbatch` |
| POST `/batches/{id}/runs/` | Start a run by hand: `printer`, which must be assigned to this batch, and optional `started_at` (not in the future, not before the printer's last run ended). The batch becomes `in_progress`. Errors: 400 `bad_start_time`; 409 `printer_not_assigned`, `printer_busy` (a run printing), `printer_unavailable` (inactive or in maintenance), `wrong_status`, `no_tariff`, `lithophane_not_approved`, `order_not_active` | `production.run_printbatch` |
| POST `/runs/{id}/finish/` | End a printing run by hand, or confirm one in `needs_review` (the figures the printer could not give): `ended_at` (not in the future, not before the start), `outcome` (`finished`, `failed`), `spools: [{"spool_id", "grams_used"}]` (at least one unless failed; none for a waiting run whose filament the printer already gave: 400 `figures_already_taken`, its grams and end time are kept), `lines: [{"part": <id>, "qty_printed": n}]` for a product with parts, or `qty` for one without (a lithophane batch defaults to its units). The run is priced, its cost shared onto the lines, and the printer is free again. Errors: 400 `unknown_part`, `duplicate_part`, `lines_required`, `lines_not_allowed`, `qty_required`, `no_active_parts`, a spool listed twice; 409 `wrong_status`, `bad_end_time`, `no_spools`, `spool_too_low` | `production.run_printbatch` |
| POST `/runs/{id}/resolve/` | Pick the part for unknown object names: `{"parts": {"<object name>": <part id>}, "remember": true}`; `remember` (default) saves the names as aliases, so the next plates match by themselves. Lines of the same part are merged. The run becomes `printed`, and its cost is shared onto the lines, once every line has a part and no figure is missing (`pending_reason`); otherwise it stays `needs_review` for the finish form. Errors: 400 `unknown_object` (not waiting on this run), `unknown_part`, `duplicate_alias` (the name still means another part: resolve with `remember: false`); 409 `wrong_status`, `waiting_for_estimate` (the plate is read again with the estimate) | `production.run_printbatch` |
| POST `/runs/{id}/cancel/` | Cancel a run that is printing; the printer is free again, and a batch left with no other run goes back to `planned` | `production.run_printbatch` |
| POST `/runs/{id}/qc/` | `lines: [{"line": <id>, "qty_good": n, "qty_rejected": n}]`, every line of the run once; each must add up to printed minus skipped (409 `qty_mismatch`). A failed or stopped run is all rejected (its whole cost is waste): it may send no lines, and a good count on it is refused (409 `failed_run_all_rejected`). The run becomes `qc_done`; no stock moves (the batch close does that). Errors: 400 `lines_required`, `unknown_line`, `duplicate_line`; 409 `wrong_status` (unless `printed`), `unit_qc_required` (lithophane runs are checked per unit when the batch closes) | `production.qc_printbatch` |
| GET `/batches/{id}/summary/` | Per part (`part`, `name`, `qty_per_product`): `needed` (qty per product × target), `printed` (pieces less skipped), `good`, `rejected`, `awaiting_qc`, `in_part_stock`, `to_print` (needed − good − awaiting QC − parts stock, at least 0); `complete_products` (the lowest good ÷ qty per product) and `complete_with_part_stock`. A product without parts is one row (`part` null); lithophane units count per unit. No money | `production.view_printbatch` |
| GET `/batches/{id}/cost/` | `filament_cost`, `electricity_cost`, `wear_cost` and `batch_cost` (the sum of the runs), `runs` (each run's costs), `parts` (`good`, `piece_cost`: the average over good pieces of runs that did not fail), `waste` (failed and stopped runs whole, rejected and skipped pieces at their cost), `product_cost`, `waste_per_product`, `complete_products` and `cost_per_good_unit` (product cost + waste per product; `null` without a complete product). Lithophane: a unit's cost is the finished runs' cost ÷ units they printed; a failed or stopped run is waste as a whole, and rejected units are waste at the unit cost. This is a preview from this batch's own good pieces; the close may complete more products from parts stock (#111) | `production.view_printbatch` + `core.view_costs` |
| POST `/batches/{id}/close/` | Body `use_part_stock` (default true), `location`. Complete products (the lowest (good + parts stock) ÷ qty per product) become one lot at the product cost (this batch's pieces first, then parts stock at its lot cost); leftover good parts go to parts stock at their own cost; the batch keeps `cost_per_good_unit` (product cost + waste per product) for the price suggestion, is `closed` and its printers unassigned. Answers `batch`, `lot` (or null), `part_lots`. Errors: 409 `runs_open` (a run printing, waiting for review or for QC), `nothing_printed` (cancel it instead), `wrong_status` (not `in_progress`), `unit_qc_required` (lithophane: `/qc/` with `rejected_units` closes it), `not_enough_parts` | `production.qc_printbatch` |
| GET `/part-stock/?product=&part=&in_stock=true` | Parts stock lots (`part`, `part_name`, `product`, `batch`, `batch_no`, `on_hand`); `unit_cost` only with `core.view_costs`. Parts are never sellable stock: stock and order figures leave them out | `inventory.view_partstocklot` |
| POST `/part-stock/{id}/scrap/` | Remove damaged parts: `qty`, `reason` (required). Counts as waste on the day. Errors: 400 `reason_required`, `qty_required`; 409 `not_enough_parts` | `inventory.adjust_partstocklot` |
| POST `/part-stock/{id}/adjust/` | Count correction: signed `qty`, `reason` (required) | `inventory.adjust_partstocklot` |
| GET `/reports/waste/?from=&to=&product=` | Waste for runs that ended in the period (IST days, both included; default this month) and parts scrapped in it. `parts`: per product and part (`part` null = the whole product) `rejected`, `rejected_cost`, `skipped`, `skipped_cost`, `scrapped`, `scrapped_cost`, `total`; `failed_runs`: per product the failed, stopped or empty runs and their whole cost; `total`, `print_cost` (the runs' cost) and `share_pct`. 400 for a bad date or product | `core.view_costs` |
| GET, POST `/settings/tariffs/`; GET `/settings/tariffs/{id}/` | Electricity tariffs: `effective_from`, `note`, `slots: [{"start": "06:00", "end": "18:00", "rate_per_kwh": "6.50"}]` covering 24 hours (400 `invalid_tariff` for a gap, overlap or bad rate). Newest first; `in_force` marks today's. A new tariff starts tomorrow or later (400 `tariff_in_past`), one per day (400 `tariff_exists`), and a tariff is never changed: there is no PATCH or DELETE. Each run copies the tariff in force at its start and is charged by its hours in each slot | read `core.view_setting`; write `core.change_setting` |

**Inventory**

| Method and path | What it does | Permission |
|---|---|---|
| GET `/stock/` | Available stock per product (on hand minus reserved) | `inventory.view_stocklot` |
| GET `/lots/`, `/lots/{id}/movements/` | Lots and their ledger; `unit_cost` is returned only with `core.view_costs` (also in the QC answer's `lot`) | `inventory.view_stocklot` |
| POST `/lots/{id}/adjust/` | Correction with a required reason | `inventory.adjust_stocklot` |

**Orders and channels**

| Method and path | What it does | Permission |
|---|---|---|
| GET, POST `/orders/`; GET `/orders/{id}/` | Orders list; POST is for manual entry (WhatsApp, marketplace by hand). List and detail show `payment_mode` (website orders: `offline` or `razorpay`, fixed when placed; empty otherwise) and `payment_method` (`razorpay`, or `upi`/`bank`/`cash`/`other` when staff recorded it; empty while unpaid). The detail adds `payment_ref`, `payment_id` and `paid_at` (online payments), and `public_token` (the customer's status link); the list adds `paid_at`. A website order's `channel_order_ref` is `Q<quote id>`, never the quote token. Errors: 400 `channel_order_ref_required`, `amount_too_large`; 409 `duplicate_order`, `product_inactive`, `channel_inactive`, `customer_inactive`, `order_no_unavailable` (retry) | `sales.view_salesorder`; create `add_salesorder` |
| POST `/orders/{id}/confirm/` | Confirms and reserves stock; takes `Idempotency-Key`. Errors: 409 `insufficient_stock`, `wrong_status` | `sales.confirm_salesorder` |
| POST `/orders/{id}/cancel/` | Cancels and releases reservations; takes `Idempotency-Key`. Errors: 409 `wrong_status` | `sales.cancel_salesorder` |
| GET, POST `/customers/`; GET, PATCH `/customers/{id}/` | Customers | `sales.view_customer` / `add_customer` / `change_customer` |
| GET, POST `/channels/`; GET, PATCH `/channels/{id}/` | Channels and commission | `sales.view_channel` / `add_channel` / `change_channel` |
| GET, POST `/listings/`; GET, PATCH `/listings/{id}/` | Channel listings (ASIN/FSN as `external_id`) and prices; `?channel=`, `?product=`, `?search=` on SKU, name and external id. `qty_pushed`, `last_synced_at` are read-only; product and channel are fixed once created. Each listing shows `qty_to_push` (available stock minus the `channel_stock_buffer` setting, default 1, never below 0; `null` for made-to-order products) beside `qty_pushed`, and `needs_push`; `?needs_push=true` lists the ones that differ (only for active products on active channels). Errors: 409 `duplicate_listing`, `product_inactive`, `channel_inactive`, `invalid_setting` (bad `channel_stock_buffer`, refused before anything is saved) | `sales.view_channellisting` / `add_channellisting` / `change_channellisting` |
| POST `/listings/{id}/mark-pushed/` | After the Owner updated Amazon or Flipkart by hand: records `qty_pushed` (body `qty`, required: exactly the figure entered there) and `last_synced_at`. Errors: 409 `no_stock_figure` (made-to-order product), `invalid_setting` (nothing is written) | `sales.change_channellisting` |
| GET `/listings/price-suggestion/?product=&channel=` | Suggested price from the cost formula (`docs/05`), with every step as a two-decimal string; nothing is stored. Errors: 400 missing or unknown id; 409 `no_cost_data`, `fees_too_high`, `invalid_setting` | `sales.view_channellisting` + `core.view_costs` |

**Shipping**

| Method and path | What it does | Permission |
|---|---|---|
| POST `/orders/{id}/record-payment/` | A payment collected outside the app (WhatsApp/Instagram, then UPI, bank or cash). Body `{"method": "upi"\|"bank"\|"cash"\|"other", "reference" (up to 57, required except for cash), "paid_at"? (not in the future, nor more than 30 days before the order was placed; default now)}`; takes `Idempotency-Key`. A `new` order is confirmed by this, so the caller also needs `sales.confirm_salesorder` for it (403 otherwise). The answer is the order detail plus `payment_result`: `confirmed`, `paid` (it was confirmed already) or `paid_not_confirmed` (the confirm failed, e.g. stock; confirm it by hand). Sets `payment_status` `paid`, `payment_method`, `payment_id` = `manual:<reference>` (`manual:cash`), `paid_at`, audited; then continues exactly as after an online payment: a `new` order is confirmed (units for made-to-order items) and a website order's confirmation email is queued. A failed confirm keeps the payment and alerts the Owner. Errors: 400 `validation_error`; 409 `not_pending` (already paid, refunded or COD), `order_cancelled`, `paid_online` (it has a Razorpay order: the webhook records that payment) | `sales.record_payment_salesorder` |
| POST `/orders/{id}/ship/` | Creates the shipment through the aggregator and deducts stock; takes `Idempotency-Key`. Answers with the shipment (no label link, since a replayed answer could hold an expired one: fetch the shipment detail). Errors: 400 bad weight or dimensions; 409 `wrong_status`; 502 `carrier_unavailable` | `sales.ship_salesorder` |
| GET `/shipments/`, `/shipments/{id}/` | Shipments; `?status=`, `?order=`, `?search=` on AWB and order number. The detail adds tracking events (newest first) and `label_url`, a short-lived download link; the label's storage key is never returned. Order detail lists its shipments | `fulfilment.view_shipment` |
| POST `/shipments/{id}/return/` | Marks return or RTO: a shipment not yet delivered becomes `rto`, a delivered one is a customer return; the order becomes `returned`. Errors: 409 `wrong_status` (lost shipment, or order not shipped/delivered) | `fulfilment.mark_return_shipment` |
| POST `/shipments/{id}/restock/` | After inspection, return unit goes back to stock. Body `{"items": [{"order_item": 7, "qty": 1, "reason": "inspected OK"}]}`; units go back with `return_in` into the lots they shipped from; damaged units are left out. Units go back into the lowest lot id first, each lot capped at what shipped from it minus what already came back to it. Errors: 400 validation (qty, reason required), `duplicate_item`; 409 `wrong_status` (order not returned), `not_in_order`, `restock_exceeds_shipped` (more than shipped minus already returned) | `fulfilment.restock_shipment` |

**Lithophane**

| Method and path | What it does | Permission |
|---|---|---|
| GET `/lithophane/`, `/lithophane/{id}/` | Units and their status (each row has `order`, `order_no` and `product`); `?status=`, `?order=`, `?batch=` (the units on one plate, e.g. for QC), `?search=` on unit code and order number, and `?plannable_for=<product id>` for the units a new batch of that product may take (`approved` or `rejected`, of an active product and an active order, not on another open batch: the same rules as planning). Every row has `source` (`store` for a web order, which has a quote; `whatsapp` otherwise) and `params` (the customer's crop, brightness and contrast; empty for WhatsApp). The detail adds short-lived `photo_url` and `preview_url` links and, for a web unit, `sliced_3mf_url` (a link to the unit's own copy of the sliced print file, `<unit_code>.gcode.3mf`, while it exists: it is deleted with the photo) and `thickness` `{min_mm, max_mm, border_mm}` (recorded when the model was sliced, so a later edit of the size does not change it; null for WhatsApp). Storage keys and the quote token are never returned, not even inside a link | `fulfilment.view_lithophaneunit` |
| POST `/lithophane/{id}/photo/` | Upload the customer's photo. Body `consent_at` (required, not in the future), `content_type` (`image/jpeg`, `image/png`, `image/webp`, `image/heic`), optional `size`. Answers the unit plus `upload_url` to PUT the image to, with the same `Content-Type` and no `Authorization` header (the admin panel PUTs straight from the browser, so the S3 bucket needs CORS allowing `PUT` from the panel's origin; in development the panel's dev server proxies `/media` to the local storage links). A new photo after a preview resets the unit to `awaiting_photo` | `fulfilment.upload_lithophane` |
| POST `/lithophane/{id}/preview/` | Attach the preview image: body `content_type`; needs the photo file to be uploaded (409 `photo_missing`); sets `preview_sent` and answers an `upload_url`. A replaced photo or preview file is deleted | `fulfilment.upload_lithophane` |
| POST `/lithophane/{id}/approve/` | Customer said OK; unlocks printing. Needs the preview file to be uploaded (409 `preview_missing`). It does not check payment (docs/04 says the customer pays after saying OK; whether unpaid units may print is an open decision). All three actions: 409 `wrong_status`, and 409 `order_not_active` when the order is not `confirmed` or `in_production` (for example cancelled) | `fulfilment.approve_lithophane` |
| POST `/lithophane/{id}/reject/` | Redo after QC failure: body `reason`; a `qc_done` unit becomes `rejected` (it can go onto a new plate) and a `ready` order goes back to `in_production`. Errors: 409 `wrong_status`, `order_not_active` (order shipped or cancelled) | `fulfilment.reject_lithophane` |

**System and reports**

| Method and path | What it does | Permission |
|---|---|---|
| GET `/users/`, `/users/{id}/` | Staff logins: `id`, `username`, `first_name`, `last_name`, `email`, `role` ("Owner" for a superuser), `is_active`, `is_superuser`, `last_login`, `date_joined`. Never the password | `auth.view_user` |
| POST `/users/` | Add a login: `username`, `password`, `role` (a group name), optional `first_name`, `last_name`, `email`. 400 for a taken username (any case), unknown role or weak password (Django's validators). Not `is_staff` | `auth.add_user` |
| PATCH `/users/{id}/` | Change `first_name`, `last_name`, `email`, `role`. 409 `self_change` for your own role, 409 `superuser_role` for a superuser's role (changed in Django admin); 403 `superuser_protected` when a non-superuser changes a superuser. Setting a role removes every other group | `auth.change_user` |
| POST `/users/{id}/set-password/` | Body `password`. Someone else's tokens are deleted, so they sign in again | `auth.change_user` |
| POST `/users/{id}/deactivate/`, `/users/{id}/reactivate/` | Switch a login off (its tokens are deleted) or on. 409 `self_change` for yourself, 409 `last_superuser` | `auth.change_user` |
| GET `/roles/` | Every role (group) with its active `users` count and `permissions` (`app_label.codename`), for the role picker | `auth.view_user` |
| GET, PATCH `/settings/` | Profit %, packing cost and the other Owner settings (the electricity rate moves to `/settings/tariffs/` in P1.8). GET returns every key with `value`, `default`, `kind`, `updated_at`, `updated_by`, plus `min` and `max` for numbers (`decimal`, `precise`, `integer`), `choices` for `choice` settings (`store_payment_mode`: `offline` or `razorpay`) and `max_length` and `format` for `text` settings (`store_contact_whatsapp`: 10–15 digits with the country code; `store_contact_instagram`: the handle without `@`; both may be empty). Switching `store_payment_mode` to `razorpay` is a 400 on that key ("Razorpay is not configured: …") unless `PAYMENT_GATEWAY=razorpay` with `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET` set (or the fake gateway where `PAYMENT_ALLOW_FAKE` is on). PATCH takes `{key: value, ...}`: decimals (`kind` `decimal`) are stored to 2 places, `precise` ones (fitted coefficients such as `lithophane_minutes_d`, which may be negative) to 6, days, the stock buffer, the spool low threshold and the price ending are whole numbers; an unknown key or bad value is a 400 listing each key, and nothing is saved. Each change keeps `updated_by` and an audit row; old batches keep their snapshots | read `core.view_setting`; write `core.change_setting` |
| GET `/audit/?table=&row=` | History of one record, newest first and paginated; also `?action=` and `?actor=` (username). Each row: `occurred_at`, `actor` (username, `null` for system jobs), `action`, `table`, `row`, `before`, `after`. Read only: the log is append-only, so writes get 405 | `core.view_auditlog` |
| GET `/dashboard/` | Printing now, orders by status, low stock, rejects per printer. `printing_now` rows carry the batch `id` and `batch` number, printer code, product SKU, qty and `started_at`. Sections by permission: `production.view_printbatch` gives `printing_now`, `printers`, `low_stock` (with `print_more`), `low_spools` (filament left but below the `spool_low_grams` setting; empty spools are left out), `reject_rate` (QC'd batches that finished printing in the last 30 days; from P1.8 in pieces, rejected / (good + rejected) over the run lines, per the run's printer), `ledger` (last nightly ledger check: `at`, `count`, `mismatch`; `null` before the first run); `sales.view_salesorder` gives `orders_by_status`, `sales.ship_salesorder` gives `ready_to_pack`; `core.view_costs` gives `stock_value`, `waste` (this month: `from`, `total`, `print_cost`, `share_pct`) and `unit_cost` on low-stock rows. A user with no permission at all gets 403 `no_role` | signed in (each section needs its permission) |

File uploads (photos, previews, labels) go to S3 with a short-lived signed link; the API only stores and returns the key and a download link that expires.

## Key actions

Each action runs in one database transaction, writes the stock movement and an audit row, and refuses with 409 if the current status does not allow it.

**Finish a run and close a batch**

`POST /runs/{id}/finish/` (run `printing` or `needs_review` to `printed`)

```
{ "ended_at": "2026-11-10T09:40:00Z", "outcome": "finished",
  "spools": [ { "spool_id": 4, "grams_used": "92.5" } ],
  "lines": [ { "part": 21, "qty_printed": 4 } ] }
```

The server prices the run (filament, electricity from the tariff snapshot, wear), shares the cost onto its lines and reduces `grams_left` on each spool. `POST /runs/{id}/qc/` then records good and rejected per line, and `POST /batches/{id}/close/` puts the complete products in stock.

**Runs follow the printer**

The reports of an assigned printer create and end print runs (`follow_runs`): a new job starts a run, the end report prices it from the slicer grams × the share printed and the run's spools, and when that cannot be done `printer_report.pending_reason` says why and the run moves to `needs_review` (the printer is free for its next print) until the finish form confirms it; a late estimate for that job still finishes it at the recorded end. The end is never after the server's time. Matching the plate's objects to parts and sending unknown names to review follow (`04-user-flows.md`). A printer that is not assigned starts no new run; a run already printing on it is still followed to its end.

**Confirm an order**

`POST /orders/{id}/confirm/` (status `new` to `confirmed`)

For every item the server reserves from lots, oldest lot first, writing a `reserve` movement. If stock is short, nothing is reserved and the answer is `409 insufficient_stock` with the shortfall per item; the order stays `new` and Production can plan a batch. Custom items skip reservation and create their lithophane units instead.

All items are checked before anything is reserved. The 409 lists every short item:

```
{ "error": { "code": "insufficient_stock", "message": "Not enough stock for 1 item(s), 2 unit(s) short",
  "fields": { "items": [ { "order_item_id": 7, "product_id": 3, "sku": "BRN-002", "requested": 4, "available": 2, "shortfall": 2 } ] } } }
```

Custom (unit-tracked) items get one `lithophane_unit` per qty (`LP-0001` and up, status `awaiting_photo`; a website item, which has a `store_quote`, gets `approved` units with the quote's photo, preview, size and settings, `approved_at` = `paid_at`) and the order is `in_production` until every unit has passed QC. When every batch-tracked item is fully reserved and every unit is `qc_done`, the order moves on to `ready`. Confirm and cancel accept an `Idempotency-Key`, so a retry after a lost response gets the first answer.

**Cancel an order**

`POST /orders/{id}/cancel/` (from `new`, `confirmed`, `in_production` or `ready` to `cancelled`)

Every active reservation is released with a `release` movement. Any other status gives `409 wrong_status`; an order with a lithophane unit that is on an open print batch or `printing` or later (`printing`, `qc_done`, `rejected`) gives `409 units_in_production`.

**Ship an order**

`POST /orders/{id}/ship/` (status `ready` to `shipped`)

```
{ "weight_g": 380, "dimensions_cm": [20, 15, 8] }
```

The server asks the aggregator for a courier and label, stores the AWB and label key, writes `ship_out` movements and snapshots `unit_cost` on each order item. Lithophane (made-to-order) items touch no stock: their `unit_cost` is the average cost per good unit of the batches that printed their units. If the aggregator call fails, nothing is deducted and the answer is `502 carrier_unavailable`, safe to retry with the same `Idempotency-Key`. The order row stays locked while the aggregator is called, so two ship requests cannot both book a label (the second gets `409 wrong_status`). The label booked at the aggregator is outside the database transaction: every booking is logged (`booked AWB ...`) before it is recorded and again on commit (`recorded AWB ...`); a booked AWB with no recorded line was rolled back and must be cancelled by hand in the aggregator's panel. If the aggregator returns only a label link, the label is downloaded and stored like any other file.

**Approve a lithophane**

`POST /lithophane/{id}/approve/` (status `preview_sent` to `approved`)

Empty body; the server stamps `approved_at`. Until then, a batch containing this unit cannot start.

## Printer bridge

The shop's printer bridge (docs/02) calls these with `Authorization: Bridge <token>` (from `manage.py create_bridge <name>`). A bridge token works only here, and staff tokens do not work here (401 both ways).

| Method and path | What it does |
|---|---|
| GET `/bridge/printers/` | Active printers with `connection=bambu_lan`: `id`, `code`, `model`, `host`, `serial_no`, `access_code` (decrypted; `null` when it can no longer be read because the key changed) |
| POST `/bridge/status/` | Body `{"reports": [...]}`, 1 to 50 reports, each `printer` (id), `state`, `reported_at`, and optional `job_name`, `job_file`, `progress_pct`, `layer`, `total_layers`, `remaining_min`, `nozzle_temp`, `bed_temp`, `error_code`, `estimate_minutes`, `estimate_grams` (`{slot: grams}`), and from P1.8 `objects` (the plate's objects, `[{"id", "name"}]`, at most 500; `null` until the bridge has read the sliced file for this job, `[]` when it was read and lists none or the plate is unknown) and `skipped_objects` (ids skipped on the printer or in the file, each once). The objects are sent with every report. Django reads the JSON body as a stream, so no Django size limit applies; a reverse proxy in front (for example nginx's `client_max_body_size`) may refuse a very large batch, and the bridge then falls back to one report at a time. All or nothing: a printer that is not an active LAN printer is a 400 and nothing is stored. A report older than the stored one is skipped (the printer still counts as heard from); one dated more than 2 minutes ahead of the server is a 400. Answers `{"applied": n}`. Changes to a printer's connection, host, serial or access code are audited (the code only as set, not set or replaced) |

## Webhooks and integrations

Outside systems never write to the tables directly. Each one has an inbound endpoint that stores the raw message as a `sync_event` first, then applies it.

| Endpoint | From | What it does |
|---|---|---|
| POST `/hooks/marketplace/{channel}/` | Marketplace tool or our polling job | Creates or updates an order from the payload; unique on (channel, channel order ref) |
| POST `/hooks/shipping/` | Shipping aggregator | Adds a `shipment_event` and updates shipment and order status. Statuses only move forward (`created`, `picked_up`, `in_transit`, then a final `delivered`, `rto` or `lost`); `delivered` sets `delivered_at` and the order to `delivered`. An unknown AWB fails the event (retried nightly). A payload that cannot be parsed is answered 400 and not stored |
| POST `/hooks/whatsapp/` | WhatsApp Business (phase 3) | Photo and reply messages for lithophane requests; before that, staff enter these by hand |
| POST `/hooks/razorpay/` | Razorpay (phase 2) | Signed with `X-Razorpay-Signature` (HMAC-SHA256 of the raw body, `RAZORPAY_WEBHOOK_SECRET`; 401 and nothing stored otherwise); a body that is not an event object is 400 `bad_payload`. Stored as a `sync_event` (source `razorpay`, external id `X-Razorpay-Event-Id`); an event already applied answers 200 `duplicate`. Applied by `sales.services.apply_payment_event`: `payment.captured` and `order.paid` find the order by `payment_ref`, check the amount (the total in paise, INR), set `payment_status` `paid`, `payment_method` `razorpay`, `payment_id`, `paid_at` and confirm a `new` order. A payment with no order id or an unknown one is not a store payment (Razorpay sends every payment on the account: Payment Links, QR codes) and is ignored. A wrong amount or currency alerts the Owner once and is not applied (the event counts as applied, so it is not retried every night). An order already settled (paid, refunded, COD) with the same payment: nothing (both events come for one payment); with another payment: Owner alert (refund one). Paid after the order was cancelled: the payment is recorded, the quote is taken back from the purge (photo kept) and the Owner alerted (refund or remake). A confirm that fails, for any reason, keeps the payment recorded and alerts the Owner. `paid_at` is the payment's `created_at` (else the event's). `payment.failed` and other events are only stored. Orders themselves are created by `POST /store/orders/`, so the own store needs no order webhook |

Rules for every inbound hook:

- **Verify first:** check the signature or shared secret before reading the body; a bad one is refused with 401 and not stored. Signed hooks are the one exception to role checks: they carry no staff token, and the valid signature is the permission (`HookSignaturePermission` in `core/permissions.py`).
- **Store, then apply:** the raw payload goes into `sync_event` with status `received`. If (source, external id) already exists as `applied`, return 200 and do nothing, so repeated webhooks are harmless.
- **Answer fast:** return 200 as soon as the event is stored; applying runs in a Celery task and sets `applied` or `failed` with the error text. A nightly job retries `failed` events and alerts the Owner if any remain.
- **Outbound:** stock numbers pushed to channels are available stock minus a small buffer, sent by a scheduled task and after every stock change, and recorded in `channel_listing.qty_pushed`.

## Public store API (phase 2)

A small set of endpoints for website customers, in the `store` app under `/api/v1/store/`. Customers do not log in.

- **Permission:** each public view (`apps/store/views.py`, base `PublicStoreView`) sets `permission_classes = [PublicStorePermission]` **and** `public_store = True`; the permission refuses any view without the flag, so every other endpoint stays deny by default. Store views take no token (`authentication_classes = []`).
- **Abuse limits:** per-IP throttling on every endpoint, by scope: `store_read` (120/min), `store_estimate` (60/min), `store_quote` (20/hour), `store_quote_submit` (60/hour), `store_order` (20/hour); env `STORE_THROTTLE_READ` and so on. Over the limit: **429** `throttled`, with `Retry-After`. The client is `REMOTE_ADDR`, or the address that the trusted proxies (`TRUSTED_PROXY_COUNT`) appended to `X-Forwarded-For`; a header the client made up never counts as a new client. The counters live in Django's cache, which must be Redis in production (`CACHE_REDIS_URL`) so the limit holds across web workers and restarts.
- **Turnstile:** creating a quote or an order also needs a Cloudflare Turnstile token (field `turnstile_token`), because slicing costs CPU. It is checked against Cloudflare with `TURNSTILE_SECRET`; a failed, missing or uncheckable token (network error, no secret), or one solved on a host that is not one of the store's origins, is **400** `captcha_failed`. The fake token `test-pass` works only with `TURNSTILE_ALLOW_FAKE` (on by default with `DJANGO_DEBUG`) and while no real secret is set, so a production server never takes it.
- **CORS:** only the store's origins (`STORE_ALLOWED_ORIGINS`, comma separated) and only on `/api/v1/store/`; staff endpoints send no CORS headers.
- **Errors:** the same error shape as above.
- **Rules:** the `store` app holds no business rules of its own beyond quotes; pricing, orders and lithophane units use the services of `production`, `sales` and `fulfilment`.

Planned endpoints (detail added by each issue):

| Method and path | What it does |
|---|---|
| GET `/store/health/` | `{"status": "ok"}`: the store frontend checks that the API answers (`store_read`) |
| GET `/store/payment/` | `{"mode": "offline" \| "razorpay", "whatsapp", "instagram"}`: how website orders are paid now and the contact links the store shows (`store_read`). A stored mode that is not valid, or `razorpay` while the server's gateway can no longer take payments (keys removed after the switch, logged as an Owner alert), reads as `offline`, so checkout never offers a payment it cannot take |
| GET `/store/lithophane/options/` | `store_read`. The active sizes in store order: `{"sizes": [{"id", "name", "width_mm", "height_mm", "orientation", "min_thickness_mm", "max_thickness_mm", "border_mm", "addon_name", "addon_price", "from_price"}], "turnaround_days", "currency": "INR"}`. `from_price` is the lowest quote for that size: an all-white panel (thinnest everywhere, no detail), add-on included, so no real photo costs less; `null` while the store cannot quote (no pricing printer or store channel). No costs or product ids. Cached for up to 10 minutes; an edit to a size, setting, tariff, printer or channel, a tariff coming into force and a new half hour (time-of-day slots) each give a fresh answer at once |
| POST `/store/lithophane/estimate/` | `store_estimate`. The instant price of a photo on a size, from what the browser measured on its preview (docs/05 "Lithophane geometry", at 0.4 mm per pixel): body `{"size", "volume_mm3", "detail_mm"}`; answer `{"price", "eta_days", "currency": "INR"}`, add-on included, no cost steps. The figures must be possible for the size: the volume between its all-white panel (the floor, as `from_price`) and width × height × thickest, each with 1 % slack for the browser's resampling, and the detail between 0 and rows × columns × (thickest − thinnest); otherwise **400** `bad_estimate` naming the field. The answer is never below the size's `from_price` (the floor's quote is a hard minimum, because a client could still send a pair of figures no real panel has). Any precision is accepted and rounded to 3 decimals. 404 for an unknown or inactive size; 409 `store_not_configured`; 400 `validation_error` for a missing or non-numeric field. The final price always comes from the real slice of the quote |
| POST `/store/lithophane/quotes/` | `store_quote`, Turnstile. Body `{"size", "params", "volume_mm3", "detail_mm", "photo_content_type", "preview_content_type", "consent": true, "turnstile_token"}`. `params` is the customer's adjustments `{"crop": [x, y, width, height] in photo pixels, "brightness": -1..1, "contrast": above 0, at most 4}`, each optional and nothing else; the content types are `image/jpeg`, `image/png` or `image/webp` (the browser crops on a canvas). Turnstile is checked first (400 `captcha_failed`, nothing created), then the figures as in the estimate (400 `bad_estimate`). Answer **201** `{"token", "photo_upload_url", "preview_upload_url", "est_price", "expires_at"}`: the browser PUTs the cropped photo and its preview render straight to the two signed links (lifetime `STORAGE_LINK_SECONDS`), with the same Content-Type. Keys live under `store/quotes/<token>/`. 400 `validation_error` without consent or with a bad type; 404 for a size not offered |
| POST `/store/lithophane/quotes/{token}/submit/` | `store_quote`. The photo is uploaded: the quote must be `awaiting_upload` and not expired (409 `wrong_status`, `fields.status` is the state or `expired`); the photo must be stored (409 `photo_missing`), not empty (400 `file_empty`) and at most 10 MB (preview 3 MB; 400 `file_too_large`). Then the checked photo and preview are copied to keys no upload link points to (`.../checked/`) and the originals deleted, so a late upload can never change what is sliced; the quote is `slicing` and the slice task is queued once the change is saved. Answer **202** `{"token", "status": "slicing"}`. Throttle `store_quote_submit` (60/hour) |
| POST `/store/lithophane/quotes/{token}/upload-links/` | `store_quote_submit`. Fresh `{"token", "photo_upload_url", "preview_upload_url"}` while the quote still waits for its photo (the links last only `STORAGE_LINK_SECONDS`); 409 `wrong_status` otherwise |
| GET `/store/lithophane/quotes/{token}/` | `store_read`. What a customer may see of a quote: `{"token", "status", "size": {"id", "name"}, "design": {"id", "name"} or null, "est_price", "final_price", "needs_acceptance", "expires_at", "preview_url", "message"}`. `final_price` once `ready`; `needs_acceptance` while a `ready` price is more than 10 % above the estimate and not yet accepted; `preview_url` a 5-minute link while the quote is live; `message` a plain sentence when `failed` (the reason stays with staff). No storage keys or costs. On read, a quote past its expiry that was never ordered becomes `expired`, and one whose slice began over 30 minutes ago, or that has waited in the queue over 6 hours without starting, becomes `failed` with an Owner alert (the worker died or never got the task); time waiting in the queue behind other quotes does not count. The preview link appears once the quote is submitted. 404 for an unknown token |
| POST `/store/lithophane/quotes/{token}/accept/` | `store_quote_submit`. The customer accepts the final price of a `ready` quote (`price_accepted_at`; accepting twice keeps the first time). Answers like the GET. 409 `quote_expired`; 409 `wrong_status` when there is no price to accept |
| GET `/store/designs/` | `store_read`. The ready-made designs on sale (published, active, with artwork) that are `ready` at one or more active sizes: `[{"id", "name", "description", "image_url" (5 minutes), "sizes": [{"size": {"id", "name", "width_mm", "height_mm", "orientation", "addon_name"}, "price"}]}]`, sorted by name; `price` is the Owner's override, else the suggested price (add-on included). No costs, no keys |
| POST `/store/lithophane/quotes/` with `{"design", "size", "turnstile_token"}` | `store_quote`, Turnstile. A quote for a ready-made design at one size, **ready at once**: no upload and no slice. It takes the design's slice at that size (its price, grams and minutes) and copies the artwork (as its photo) and the print file under its own `store/quotes/<token>/checked/`, so it is ordered, paid, made into an `approved` unit (on the design product) and purged exactly like a photo quote. Accepted, 7-day expiry; no photo consent is recorded (there is no photo of theirs; checkout records consent for the order), and its params hold only the design and the thickness. The files are copied before the quote row is written and deleted again if anything fails. Submit and upload links answer 409 `wrong_status`. Answer **201** like `GET /store/lithophane/quotes/{token}/`. 404 for an unknown, unpublished or inactive design, or a size it is not ready at |
| POST `/store/orders/` | `store_order`, Turnstile. Body `{"quote": token, "name", "phone", "email", "address": {"line1", "line2"?, "city", "state", "pin"}, "photo_consent": true, "turnstile_token"}`. The phone is an Indian mobile (stored as its 10 digits; `+91`, a leading 0, spaces and dashes are dropped), the email is required (the confirmation goes there), the PIN has 6 digits; 400 `validation_error` naming the field, also without `photo_consent`. Turnstile first (400 `captcha_failed`). Then, in one transaction: the quote must be `ready` (409 `quote_not_ready`), its price accepted (409 `price_not_accepted`), not expired (409 `quote_expired`) and at least Rs 1 (409 `store_not_configured`); the customer is reused only when phone, name, email and address all match an active one, otherwise a new one is made (a public call never changes an existing customer); the order goes on the `website` channel with `channel_order_ref` = `Q<quote id>` (one order per quote; the token, the customer's secret, is never shown to staff), one item for the design product (a design quote) or else the size's product, with `store_quote` set and no shipping fee; a design no longer on sale (unpublished, inactive) is 409 `design_unavailable`. The quote's price already includes the add-on and `store_gst_pct`, so the item is recorded GST-exclusive with `gst_rate` = `store_gst_pct`, priced so the total is the quote's price (a paisa below at most). The quote becomes `ordered` and the transaction commits. The order's `payment_mode` is `store_payment_mode` at that moment and never changes, so placing it again after a switch keeps its own mode, with one exception: an online order whose Razorpay order never opened (the gateway failed, so no money can have been taken) becomes offline when it is placed again while the shop is offline, and the customer is told how to pay. **Offline** (the default): no Razorpay order is opened; after commit an "order received" email tells the customer how payment works (sent by the worker, retried like the confirmation; skipped if the order is paid meanwhile). **Razorpay:** then the Razorpay order for the total is opened (`payment_ref`), holding only that order's row, so a slow gateway never holds up order numbers; a gateway failure is **502** `payment_unavailable` and leaves the order without a `payment_ref`, which placing it again fills in. Answer **201** `{"order_no", "public_token", "status", "payment_status", "total", "payment_mode", "contact": {"whatsapp", "instagram"}, "razorpay_order_id", "key_id", "amount" (paise), "currency": "INR", "prefill": {"name", "email", "contact"}}` for Razorpay Checkout (`key_id` is empty with the fake gateway, and `razorpay_order_id` and `key_id` are empty for an offline order). The same quote with the same details (as stored after cleaning) answers **200** with the same order; other details are 409 `order_exists` (no customer data in the answer, so a quote token alone never shows whose order it is, and a changed address is never silently dropped); a paid order is 409 `already_paid` with `fields.public_token`; 409 `order_cancelled` once that order was cancelled. 404 for an unknown or test quote; 409 `store_not_configured` without an active `website` channel |
| GET `/store/orders/{public_token}/` | `store_read`. The thank-you page: `{"order_no", "status", "payment_status", "total", "placed_at", "payment_mode", "contact", "unpaid_days"}`; `contact` (`{"whatsapp", "instagram"}`) and `unpaid_days` (`store_offline_unpaid_days`) are set only while an offline order is unpaid, else null. 404 for an unknown token. The order number is never the key: it can be guessed |
| POST `/hooks/razorpay/` | Signed payment webhook (see "Webhooks and integrations") |

## Backend code layout

One Django project (modular monolith, as in the tech stack). Each app owns its tables from the database design.

```
backend/
  manage.py
  mstmakes/            settings, urls, celery
  apps/
    core/              setting, audit_log, sync_event, permissions, error format
    catalog/           product, printer, filament_spool
    production/        print_batch, printer_assignment, print_run, print_run_line, cost snapshot
    inventory/         stock_lot, stock_movement, stock_reservation
    sales/             channel, channel_listing, customer, sales_order, order_item
    fulfilment/        shipment, shipment_event, lithophane_unit
    store/             (phase 2) public store endpoints, lithophane_quote
```

Inside each app: `models.py` (tables and check constraints), `services.py` (all business rules), `serializers.py`, `views.py`, `urls.py`, `tests/`.

| Rule | Where it lives |
|---|---|
| Stock changes: write movement, update lot, lock the row | `inventory/services.py`; nothing else may touch `stock_lot` counts |
| Batch start, finish, QC, cost snapshot | `production/services.py` |
| Reserve on confirm, release on cancel | `sales/services.py`, calling the inventory service |
| Create shipment, restock after return | `fulfilment/services.py` |
| Role checks | `core/permissions.py`, one class per role set, set on each view |
| Audit rows | `core/audit.py`, called from the services, not from views |

Views stay thin: check the role, validate input, call one service function, return the result. The same service functions are used by Celery tasks and the webhook handlers, so a rule is written once.

The first skeleton (models, migrations, the inventory and production services, and the batch and stock endpoints with tests) is in `backend/` in the project folder.

## Open questions

- **Aggregator choice** decides the shipping call and the `/hooks/shipping/` payload; the code keeps it behind one small interface until two are tested.
- **Marketplace connector:** a rented multichannel tool or manual entry first (see the plan). The `/hooks/marketplace/` shape is a guess until one is chosen.
- **Admin screens (decided):** a React admin panel in `admin/` on these endpoints (see `02-tech-stack.md`); Django admin stays as a superuser back office.
- **Token lifetime:** one token per login that never expires is simplest; expiry after some days is safer. Decide with the roles document.
- **Real-time printer status** (Bambu MQTT) is future scope and would add a worker, not new public endpoints.
- **Public store API** (phase 2): see [Public store API](#public-store-api-phase-2) above. Endpoint details are filled in by the phase-2 issues as they are built.
