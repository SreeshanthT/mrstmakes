# Mr. ST Makes: database design

Detail page for the system architecture plan (`01-system-architecture-plan.md`). It turns the data model there into tables for PostgreSQL, written to map one-to-one onto Django models. Table and column names are proposals to confirm before the first migration.

Live copy: https://claude.ai/artifact/UJbCKpN27NQJTJkHHTA1be

## Conventions and main decisions

- **Keys:** every table has a numeric auto id. Things people read aloud also get a unique code: batch number (e.g. MSM-20261128-01), order number, lithophane unit code.
- **Money:** stored as numeric(12,2) rupees, never floating point. Each row that depends on a price or cost stores the amount it used at the time (a snapshot), so later changes to a rate do not rewrite old orders or batches.
- **Time:** all timestamps are stored in UTC and shown in IST.
- **Status fields:** a short fixed list of values per table (listed below), enforced in the database with a check constraint.
- **Stock is a ledger:** stock changes are never edited in place. Every change is a new row in a movement table, and the counts on a stock lot are a cached total that can always be rebuilt from the movements.
- **Tracking level:** each product is marked per batch or per unit. Per-batch products only have batch and lot rows; per-unit products (lithophane and other custom work) also get one row per unit.
- **Files** (photos, previews, STL files, labels) live in S3. The database stores only the file key.
- **Soft delete:** products, customers and printers are marked inactive, not deleted, so old batches and orders keep their links.
- **Staff logins and roles** use Django's own user, group and permission tables; they are not redesigned here (see `03-roles-and-access.md`).

## Entity overview

```mermaid
flowchart TB
  subgraph CP[Catalog and production]
    product; product_part; part_alias; printer; printer_assignment
    print_batch; print_run; print_run_line; print_run_spool_usage; filament_spool; component; bom_line
  end
  subgraph INV[Inventory]
    stock_lot; stock_movement; stock_reservation
    part_stock_lot; part_stock_movement
  end
  subgraph SAL[Sales]
    channel; channel_listing; customer; sales_order; order_item
  end
  subgraph FUL[Fulfilment]
    shipment; shipment_event; lithophane_unit
  end
  subgraph STO[Store, phase 2]
    lithophane_size; lithophane_quote
  end
  subgraph SYS[System]
    setting; electricity_tariff; tariff_slot; audit_log; sync_event
  end
  CP -->|a closed batch's complete products become a stock lot; leftover parts become parts stock| INV
  INV -->|orders reserve units from lots| SAL
  SAL -->|orders ship; custom items get units| FUL
  STO -->|a paid quote becomes an order and a unit| SAL
```

The diagram groups the tables; the sections below list each table's columns. Foreign keys are named after the table they point to, for example `batch_id` or `order_id`. The product table is referenced from batches, lots, order items and channel listings.

## Catalog, printers and production

Every table also has `id`, `created_at` and `updated_at` (see conventions). Only the columns that matter are listed.

**product**

| Column | Type | Notes |
|---|---|---|
| sku | text, unique | Short code, for example `DSK-001` |
| name | text | |
| category | text | brain-toy, decor, gadget, toy, lithophane, honeycomb (P2.10: honeycomb wall art, unit-tracked) |
| tracking_level | text | `batch` or `unit`; lithophane and custom items use `unit` |
| base_price | numeric(12,2) | Default selling price before channel overrides |
| stl_key | text | S3 key of the print file |
| weight_g | numeric(8,2) | Filament per good unit |
| print_minutes | integer | Per unit, used for the cost estimate |
| reorder_level | integer, default 0 | The dashboard suggests "print N more" when available stock falls below it (N = 2 × reorder level − available, so stock refills to twice the level); 0 turns the alert off |
| active | boolean | Hidden from new listings when false |
| deleted_at | timestamptz | Soft delete |
| is_design | boolean, default false | A ready-made lithophane design (P2.6): the shop's own artwork, sold per lithophane size |
| design_image_key | text | Storage key of the design's artwork (`catalog/designs/<product id>/<random>.<ext>`); never returned, only short-lived links |
| design_image_pending_key | text | New artwork asked for but not confirmed yet (`/design-image/confirm/` swaps it in once the file is there) |
| store_published | boolean, default false | Shown in the store's designs tab; needs artwork |
| store_description | text (up to 1000) | The line the store shows under the design |
| store_featured | boolean, default false | Shown in the store home page's "Trending" row; only while on sale |
| store_sort | integer ≥ 0, default 0 | Position in the store and on the home page: 1, 2, … first, then the designs without one (0), each by name |
| specs | jsonb, default `[]` | (#335) Shown with the product: at most 20 `{label, value}` (each up to 80 characters), e.g. Size, Colour, Material |
| process_profile_id, filament_profile_id | FK `slicer_profile`, nullable | (#335) How it is printed: an active profile of that kind when chosen |
| filament_material, filament_colour | text (40) | (#335) e.g. `PLA Matte`, `Black` |
| units_per_plate | integer ≥ 1, default 1 | (#335) How many come off one plate of its sliced file |
| sliced_3mf_key | text | (#335) The sliced Bambu file its grams and minutes per unit were read from (`production.slice_totals.read_totals`, every plate added up, divided by `units_per_plate`, into `weight_g` and `print_minutes`, which are read-only in the API). Never returned |
| store_price | numeric(12,2), nullable | (#338) The shop's price (MRP, GST included), set by the Owner (`catalog.price_product`); above 0 (`product_store_price_positive`) |
| shop_published | boolean | (#338) Listed in the store's shop: needs a store price (`product_shop_needs_price`), and in `apps/catalog/shop.py` an active, batch-tracked non-design product with a photo |
| plate_grams, plate_minutes | numeric(10,2), int, nullable | (#335) The sliced file's totals for one plate (at most 100000 g or minutes, else the file is refused); a change of `units_per_plate` works the per-unit figures out again from them |
| stl_pending_key, sliced_pending_key | text | (#335) Uploads asked for but not confirmed yet (the two-step upload) |

**product_image** (#335): a product's photos, in `sort_order`; at most 12. `key` (never returned), `alt` (160), `sort_order`, `ready` (false until the file arrived). Removed photos are deleted after commit. Category `accessory` (#335) is for pieces sold with another or on their own, such as a honeycomb's desk stand.

Check constraints: `is_design` only on a `lithophane` product with `unit` tracking; `store_published` only on a design; `store_featured` only while `store_published`. A design created from the admin's Ready-made designs page gets the next free SKU `DSN-0001`, `DSN-0002`, …. Publishing also needs artwork and at least one `ready` design slice of an active size (checked by the API).

**design_slice** (P2.6): a ready-made design sliced at one lithophane size

| Column | Type | Notes |
|---|---|---|
| product_id, size_id | FK | Unique together: one slice per design and size |
| params | jsonb | What it was built with: the size's thickness and border, and the artwork key |
| grams, minutes | numeric(10,2), integer | From the real slice (costs: shown only with `core.view_costs`) |
| sliced_3mf_key | text | `catalog/designs/<product>/slices/<size>-<request>.gcode.3mf` (each run its own file; the previous one is deleted once the new one is saved); links only, never the key |
| suggested_price | numeric(12,2) | The store price from the slice, as for a customer quote (`quote_price`, add-on included) |
| price_override | numeric(12,2), nullable | The Owner's own price (above 0); kept when the design is sliced again |
| status | text | `slicing`, `ready`, `failed` (`failure_reason` for staff) |
| slice_started_at | timestamptz | When the slicer worker began |
| slice_profiles | jsonb | The `slicer_profile_version` ids it was sliced with: `{"machine", "process", "filament"}` (#237) |
| price_steps | jsonb | (#334) The price steps (`quote_price`: filament, electricity, printer wear, frame print, components, … rounding, suggested_price) as strings, saved when the slice was priced (and re-priced by a bill-of-materials change) or worked out again; `{}` before #334. The order page shows them to the Owner |
| slice_request | integer | Counts each request to slice; a worker saves only the latest request's result, an older run drops its file |
| stock_product_id | FK `product`, one-to-one, protect, nullable | (#362) The design printed ahead at this size: a batch-tracked `lithophane` product (`<design sku>-<size>`, made by Make stock product). While it has stock the store sells it from stock at the slice's price (never through `store_price`, never on /shop); new artwork, or a size with a new width, height, border or thickness, unlinks it (the product keeps its stock); while the slice is being sliced again the size is off sale, its stock included |

The price a design sells at is `price_override`, else `suggested_price`. New artwork slices the design again at every active size (slices of inactive sizes are failed). A slice still `slicing` 30 minutes after it began, or not begun after 6 hours, is `failed` when the slices are read, and the Owner is alerted.

**product_part** (P1.8)

| Column | Type | Notes |
|---|---|---|
| product_id | FK | Unique together with the name, ignoring case |
| name | text | For example `Leg` |
| qty_per_product | integer | Pieces of this part in one product; more than 0 |
| weight_g | numeric(8,2), default 0 | One piece; shares a run's cost between its parts (0 = share by piece count) |
| active | boolean | A part used on a run is deactivated, never deleted |

A product without parts is printed as a whole and counts as one part, qty 1, with no row here. Unit-tracked products (lithophane) cannot have parts.

**part_alias** (P1.8)

| Column | Type | Notes |
|---|---|---|
| part_id | FK | |
| product_id | FK | Copied from the part, so the database can keep an alias unique per product |
| alias | text | An object name from the sliced file that means this part, saved when a person resolves a run; unique per product, ignoring case |

**frame_size** (P2.10, `honeycomb` app; #244): the honeycomb frames the store offers ([honeycomb.md](honeycomb.md)). Sizes are data, made inactive, never deleted. Since #327 each honeycomb product (Honeycomb (all black), Black & white, Line art) has its own frames.

| Column | Type | Notes |
|---|---|---|
| name, shape | text | Name shown to customers (e.g. `Medium`); shape `rect`, `hexagon` or `circle`. Name unique per product (`style`) and shape, ignoring case |
| style | varchar(10) | (#327) The honeycomb product: `honeycomb` (all-black), `duo` (black & white) or `line` (line art); default `honeycomb`. The store's studio for that product lists only its frames, and a piece is priced in its frame's style (another is a 400). A migration (`honeycomb/0014`) made the existing frames `honeycomb` and copied each as a `line` frame (same values and bill of materials; a printed part's file is not shared, its numbers stay as typed ones), moving line-art quotes and design prices to the copies. `honeycomb/0020` does the same for `duo`: each `honeycomb` frame gets a black & white copy (same values, stands and bill of materials), unless a `duo` frame of that name and shape already exists, which is used instead; black & white quotes and design prices still at an all-black frame move to it |
| stand_portrait_id, stand_landscape_id | FK `product`, nullable, protect | (#336) The desk stand that fits the frame in that orientation (its slot follows the frame's bottom edge): a batch-tracked `accessory` product, checked when chosen. "Make the stand products" creates and links them. `stand_grams` and `stand_minutes` (#327) were dropped by `honeycomb/0016` |
| art_width_mm, art_height_mm | numeric(5,1) | The picture area inside the frame, entered as a portrait (landscape swaps them); 60–480 |
| frame_width_mm | numeric(4,1) | Default 12; 9–30 (9 mm or more leaves room for the keyholes) |
| allow_portrait, allow_landscape | bool | At least one; an equal-sided size is one piece (portrait only) |
| addon_name | text | Optional: what the store says comes with it (e.g. a hanging kit). There is no fixed price: each piece is priced from its photo, plus the frame's bill of materials (`bom_line`). `addon_price` was dropped in P2.14 (#320; honeycomb/0011), after `catalog/0018` turned it into a `bom_line` |
| product_id | FK | A unit-tracked `honeycomb` product (checked when chosen) |
| process_profile_id, filament_profile_id | FK, nullable | `slicer_profile` for this size instead of the honeycomb default; an active profile of that kind |
| white_filament_profile_id | FK, nullable | (#309) The filament of the white part of black & white and line art; empty = the `honeycomb_white_filament_profile` default (seeded: "Matte white PLA"). A `duo` or `line` frame without a white filament (its own or the default) is not offered |
| active, sort_order | bool, int | The store lists active sizes by `sort_order` |

A size must fit the A1: printed shorter side at most 254 mm, longer side at most 508 mm (two panels above 254 mm). The check is the engine's `spec_problem`, and the API refuses with its reason. A migration seeds the `HONEYCOMB` product and the old app's six sizes: Small, Medium and Large rectangles; Medium hexagon; Medium circle; Medium oval. All have a 12 mm frame.

**honeycomb_unit** (P2.10; #249): one honeycomb piece to print.

| Column | Type | Notes |
|---|---|---|
| order_item_id, quote_id | FK, FK nullable | The order item; the quote it came from (website) |
| unit_code | text, unique | `HC-0001` and up |
| status | text | `awaiting_build` (no print files yet), `built` (zip and sliced files ready), `printing`, `done`, `cancelled` |
| batch_id | FK nullable → print_batch | The plate it is (or was last) printed on (#372); `SET NULL` |
| frame_spec, settings, slice_profiles, build_stats | jsonb | Copied from the quote: the frame as priced, the customer's settings, the profile versions of the slice |
| consent_at | timestamptz | |
| photo_key, prepared_key, client_preview_key, final_preview_key, stl_zip_key | text | The unit's own copies under `honeycomb/<unit_code>/`; never returned, links only |
| sliced_keys | jsonb | `{part file name: sliced .3mf key}`, the unit's own copies |
| photo_deleted_at | timestamptz | |
| legacy_number | text, unique, nullable | The old app's `HC-…` order number, for imported orders (#252); also the order's `channel_order_ref` |

After payment, `sales.confirm_order` sends an item in the `honeycomb` category to `honeycomb.services.create_units`; it no longer goes to the lithophane units. The unit takes copies of the quote's photo, prepared image and client preview, and takes over its parts zip and sliced files, so a paid order is `built` with no manual step. The quote's own folder is then deleted, once the transaction commits. Cancelling an order cancels its honeycomb units, unless one is `printing` or `done` (409 `units_in_production`). An unpaid website order cancelled by the nightly job lets its honeycomb quote go, as it does lithophane quotes.

**Status steps (#250):** staff move a unit `built` → `printing` → `done`, and `printing` → `built` to undo a mistake; any other step is 409 `wrong_status`. `cancelled` comes only from cancelling the order. Each step is audited. A honeycomb order item is done when as many of its units as its `qty` are `done`, so a paid honeycomb order goes `in_production` → `ready` the same way lithophane orders do.

**In print batches (#372):** a honeycomb product is printed through batches like lithophanes: production picks the units from the product's category (`honeycomb` gives honeycomb units, any other made-to-order product lithophane units). A batch takes `built` units of its product, of a confirmed or in-production order, that are not on another open batch. The first run moves them to `printing`; the unit QC moves each to `done` (good) or back to `built` (rejected: it waits for another plate, keeping the closed batch until it is planned again). A cancelled run with nothing else printed puts them back to `built`; a cancelled batch also unlinks them. Once a unit has been on a batch its manual status steps are refused (409 `unit_in_batch`): a rejected piece waits for a new plate, so its old batch's counts and costs stay true. Once its batch has started printing it is not rebuilt (its print files must not change under the plate; a planned plate with no runs takes the new files). Cancelling its order takes it off a planned batch that printed nothing (#373); on a batch that started printing the order cannot be cancelled. A piece spans several plates (one per part), so a run counts each piece only once: on the batch's first plate that did not fail; later plates add their cost but no pieces. A shipped honeycomb item's cost is the average cost per good unit of the batches that printed its `done` units, as for lithophanes.

**Rebuild (#250):** while a unit is `awaiting_build` or `built`, and its photo is still kept, staff can rebuild it. The task `apps.honeycomb.tasks.build_unit` runs on the `honeycomb` queue and builds the parts from the unit's own prepared image, settings and frame spec. Each build writes into its own folder (`honeycomb/<unit_code>/build-<time>/`), so the unit's files stay as they were until the new ones are saved on it. It then stores the zip and the print preview (`final_preview_key`), sets `build_stats` (with `built_at`) and the status `built`, and drops `sliced_keys` and `slice_profiles`, since those belong to the old build; the old zip, preview and sliced files are deleted after commit. A build that finds the unit printing, cancelled or purged meanwhile deletes its new files and changes nothing. A failed build deletes its new files, leaves the status and the files as they were, puts the reason in `build_stats.error` (with `failed_at`), and raises an Owner alert.

**Photo retention (#250):** `purge_honeycomb_photos` runs nightly at 04:25 IST (also a management command). It uses the lithophane rule: `fulfilment.photo_clock` plus `lithophane_return_window_days`, with cancelled orders at once. The unit's whole folder (photo, prepared image, previews, zip, sliced files) is deleted, every key is blanked, `photo_deleted_at` is set and an audit `delete` on `honeycomb_unit_files` is written. A storage failure is alerted and retried the next night. After that a unit cannot be rebuilt (409 `photo_deleted`); a unit with no prepared image or frame (for example an imported one) answers 409 `no_prepared_image`. The order is always locked before the unit, as `cancel_order` does. An imported unit (`legacy_number`, #252) whose order was already `shipped` or `delivered` in the old app has no shipment here, so `photo_clock` never starts for it: its window counts from the import (`created_at`).

**honeycomb_quote** (P2.10, `honeycomb` app; #245): one customer's honeycomb piece, from the photo upload to the order.

| Column | Type | Notes |
|---|---|---|
| token | uuid, unique | The only id a customer ever sees |
| status | text | `awaiting_upload` → `preparing` (the person is cut out on the honeycomb worker) → `ready` (the prepared image is there; the customer designs the piece) → `pricing` → `priced` (#247) → `ordered` (#249); or `failed`, `expired` |
| consent_at | timestamptz | The customer agreed to us using the photo |
| photo_key, prepared_key, client_preview_key, stl_zip_key | text | Storage keys under `store/honeycomb/<token>/`; never returned, links only. `prepared_key` is the LA PNG: tone and subject mask |
| sliced_keys | jsonb | `{part file name: sliced .3mf key}` (#247) |
| frame_id, frame_spec, settings | FK nullable, jsonb, jsonb | The piece as priced: the frame, a snapshot of its spec, the cleaned settings (#246, #247) |
| est_grams, est_minutes, est_price; final_grams, final_minutes, final_price | numeric, int | The instant estimate and the exact figures from the slice; `priced` needs `final_price` |
| price_accepted_at | timestamptz | |
| slice_profiles | jsonb | The slicer profile versions of the exact slice |
| price_steps | jsonb | (#334) The price steps (`quote_price`: filament, electricity, printer wear, frame print, components, … rounding, suggested_price) as strings, saved by the exact price; a ready-made design's customer quote copies its pricing quote's or worked out again; `{}` before #334. The order page shows them to the Owner |
| failure_reason | text | For staff and logs only; the customer sees a generic message |
| prepare_started_at, price_started_at, expires_at | timestamptz | `price_started_at` marks the current price request (a step that finishes after a newer one, or after expiry, drops its files); `expires_at` = created + `HONEYCOMB_QUOTE_KEEP_HOURS` (env, default 48) |
| is_test | bool | A staff test slice of a frame (reference portrait), or a design's pricing quote; never served on customer endpoints |
| sold_design_id | FK `honeycomb_design`, nullable | (#298) A customer's quote of a ready-made design; checkout checks the design is still on sale in that frame |
| design_id | FK `honeycomb_design`, nullable | (#298) Set on a ready-made design's pricing quote at one frame: it never expires (100 years), the purge and a frame's last test slice skip it, and it is replaced (row and folder) when the design is priced again |

**Preparing:** the task `apps.honeycomb.tasks.prepare_photo` runs on the `honeycomb` queue. It refuses a file that is not an image or is over 40 MP, runs `engine.prepare` (rembg, `u2net_human_seg`) and stores `checked/prepared.png`. A passing error is retried once. A quote still `preparing` 20 minutes after the worker began, or never begun after 6 hours, is `failed` on the next read, with an Owner alert.

**Exact price (#247):** asking for the price (`ready` or `priced`) fixes the frame, a snapshot of its spec and the cleaned settings, with the estimate, and drops any earlier price and its files. The status becomes `pricing`. Then two steps run:
- `build_quote` (honeycomb queue) stores every part in a zip (`stl_zip_key`) under `checked/price-<request time>/`. Each price request writes into its own folder, so a superseded run can only touch its own files;
- `slice_quote_parts` (slicer queue) slices each part on its own plate with `profiles.resolve("honeycomb", frame)`. The joiner is sliced once and counted twice. It stores each sliced file in the same folder, sets `final_*`, `slice_profiles` and `priced`, and extends `expires_at` to at least 48 hours from then, as lithophane quotes do.

`price_accepted_at` is set at once when the final price is at most 10 % above the estimate. A failure, or no price 2 hours after the request, puts the quote back to `ready` (`failure_reason` starts with `[price]`), with an Owner alert. The customer can then try again with the same photo.

**Purge:** `purge_honeycomb_quotes` runs nightly at 04:20 IST (also a management command). A quote never ordered loses every file made from the photo once it has expired, and is set `expired`. The whole folder `store/honeycomb/<token>/` is deleted (`storage.delete_folder`), so files a worker wrote before it died, without saving their keys, go too. Ordered quotes are left alone, because their files belong to the unit. A storage failure keeps the keys, is alerted, and is retried the next night.

**honeycomb_design** (P2.12, `honeycomb` app; #298): a ready-made honeycomb artwork the shop sells. Made inactive, never deleted.

| Column | Type | Notes |
|---|---|---|
| name, description | text (120, 1000) | Shown in the store |
| art_key, art_pending_key, prepared_key | text | Storage keys under `catalog/honeycomb-designs/<id>/`; never returned, links only. The art is uploaded in two steps (pending, then confirmed) |
| status | text | `no_art` → `preparing` (cut out on the honeycomb worker, `prepare_design`) → `ready`, or `failed` (with `failure_reason`; also when stuck preparing, as for quotes) |
| prepare_started_at, prepare_request | timestamptz, int | The request number moves on with new art, so an older run drops its result |
| orient, settings | text, jsonb | `portrait` or `landscape`, and the engine settings (cleaned; no frame or orientation) |
| published, featured, sort, active | bool, bool, int, bool | On sale; on the store home page; position (1, 2, … first, 0 = none); active. Checks: `published` only when `ready`, `featured` only when `published` |

**honeycomb_design_price** (#298): a design at one frame. `design_id`, `frame_id`, `quote_id` (the staff pricing `honeycomb_quote`, built and sliced like a customer piece), `price_override` (> 0, the Owner's price), `failure_reason` (pricing could not start, e.g. no pricing printer). Unique (design, frame). Its state and price are the quote's: `pricing`, `priced` (the price sold at is the override, else the quote's `final_price`) or `failed`. A design is on sale at a frame when it is published, active and `ready`, the frame is active, printable and offers its orientation, and the frame is priced. `stock_product_id` (#361; one-to-one, PROTECT, null): the design printed ahead in this frame, a batch-tracked `honeycomb` product (`HCD-<design>-<frame>`, made by Make stock product). While it has stock the store sells it from stock at the design's price (never through `store_price`, never on /shop); a new art, orientation or settings unlinks it (the product keeps its stock).

**Rules:** new art, a new orientation or new settings take the design off sale, clear the Owner's prices (they were set for other files) and price it again at every frame that offers its orientation; a frame not offered then loses its old pricing quote, so it never sells older files when offered again. Re-price also takes it off sale until the new prices are in; a frame whose new price cannot start keeps the old one and says why. On sale needs at least one priced frame (400 `design_not_ready`). The customer quote records the design (`honeycomb_quote.sold_design_id`); checkout refuses it with 409 `design_unavailable` once the design is no longer on sale in that frame. A customer's design quote (`POST /store/honeycomb/quotes/` with `design`) is a `honeycomb_quote` made `priced` and accepted at once, with copies of the art (as its photo), the prepared image, the parts zip, the sliced files and the print preview (as its client preview) under its own folder. Checkout, units and retention then treat it as a photo quote.

**component** (P2.14): a bought part that goes into a finished piece, such as the LED strip, USB port and switch of a lithophane frame. Bills of materials on lithophane sizes and honeycomb frames pick from these, so a new cost reaches every price that uses it. Made inactive, never deleted.

| Column | Type | Notes |
| --- | --- | --- |
| id | PK | |
| name | varchar(120) | Unique in any case (`lower(name)`); spaces tidied |
| unit | varchar(4) | `pc` (piece), `m` (metre) or `g` (gram): what `unit_cost` is per |
| unit_cost | decimal(10,2) | 0 or more. Read only with `core.view_costs`; every change is audited with its old value |
| notes | varchar(500) | Optional: supplier, rating |
| active | bool | An inactive component cannot be added to a bill of materials |
| created_at, updated_at | timestamptz | |

**bom_line** (P2.14): one line of a bill of materials: what a lithophane size or a honeycomb frame needs besides its own print. Either a bought **component** × quantity (the LED strip, USB port and switch of a lithophane frame; a wall hook) or a **printed** part made here (the photo frame itself, a back cover), whose grams and minutes the admin types in or reads from its sliced Bambu `.3mf`. The totals are `components_cost` and `printed_cost`; prices include them from #320. A line is configuration, so removing it deletes it (and a printed part's file; the audit log keeps it).

| Column | Type | Notes |
| --- | --- | --- |
| id | PK | |
| lithophane_size_id | FK, nullable, cascade | Exactly one of this and `frame_size_id` is set (check) |
| frame_size_id | FK, nullable, cascade | `honeycomb.frame_size` |
| kind | varchar(12) | `component` (a bought part × quantity) or `printed` (#319) |
| component_id | FK, nullable, protect | Required for `component` lines, empty for printed parts; active when added; once per size or frame (unique) |
| qty | decimal(10,3) | Above 0, at most 3 decimal places (0.6 m of LED strip); always 1 for a printed part |
| name | varchar(80) | Printed parts only, required: e.g. `Front frame`; once per size or frame, ignoring case (unique) |
| source | varchar(8) | Printed parts only: `typed` (grams and minutes typed in, both required) or `file` (read from the sliced `.3mf`; empty until a file is read) |
| grams, minutes | decimal(10,2), int, nullable | Printed parts only, 0 or more. From a file: every plate's time and every filament's grams added up (`production.slice_totals.read_totals`) |
| filament_cost_per_kg | decimal(10,2), nullable | Printed parts only; empty uses the `lithophane_cost_per_kg` setting. A cost: read only with `core.view_costs` |
| sliced_3mf_key, pending_3mf_key | varchar(255) | The stored sliced file and the upload in progress (`catalog/bom/{line}/…`); never returned by the API. Typing numbers or removing the part deletes the file |
| sort_order | int | The list order; a new line goes last |
| created_at, updated_at | timestamptz | |

Component line cost = `component.unit_cost × qty`, rounded to paise; `components_cost` adds them. **Printed part cost** = the print steps of "Price from an estimate" without the price tail (`sales.print_cost`): filament (grams × the line's cost per kg) + electricity by the tariff in force + printer wear for its minutes, on the store pricing printer (`store_pricing_printer`). Worked example: 50 g, 120 min, 900 / kg, a 100 W printer at 6.00 / h of wear, 8 / kWh: 45.00 + 1.60 + 12.00 = **58.60**. `printed_cost` adds the parts; a file part still waiting for its file counts 0. Every store price of the size or frame includes both, as the `frame_print` and `components` steps (#320, "Price from an estimate"). **Re-pricing (#320):** a change to a bill of materials (a line added, changed or removed, a sliced file read) or to a component's `unit_cost` works the suggested prices of the ready-made designs at the sizes and frames concerned out again, from the grams and minutes they were sliced at: a lithophane design's ready `design_slice.suggested_price`, a honeycomb design's priced staff quote's `final_price`. The Owner's own prices (`price_override`) and customers' quotes already priced are left as they are; when the store cannot price (no pricing printer or tariff) the old prices stay. A design slice or design quote still slicing during the change is priced again from the list as it is when its result is saved. A component's `active` flag does not change costs (an inactive component on a list still counts), so only `unit_cost` re-prices. **Migration of the add-on** (`catalog/0018`): each size and frame with `addon_price > 0` got a component named after its `addon_name` (or "Add-on") at that price and a line × 1; an equal name at an equal price shares one component, the same name at another price gets the size's name added.

**lithophane_size** (P2.2): the flat lithophane sizes the store offers. They are data, so a new size needs no code; made inactive, never deleted.

| Column | Type | Notes |
|---|---|---|
| name | text, unique ignoring case | For example `15 x 20 cm` |
| width_mm, height_mm | numeric(6,1) | More than 0 and at most 256 (the A1's build volume) |
| orientation | text | `portrait`, `landscape` or `square`, set from the sizes on save |
| min_thickness_mm, max_thickness_mm | numeric(4,2) | Default 0.80 and 3.00; 0 < min < max (docs "Lithophane geometry") |
| border_mm | numeric(4,1) | Default 3.0; twice the border must be less than both sides |
| addon_name | text | Optional: what the store says comes with the size, such as a wooden stand. Its cost is a line of the size's bill of materials (`bom_line`). `addon_price` was dropped in P2.14 (#320; catalog/0020), after `catalog/0018` turned it into a `bom_line` |
| product_id | FK | A unit-tracked lithophane product (checked when chosen, in the service and in Django admin), so orders and print plates group by size. A product that sizes use keeps its category and tracking level (400 `product_has_sizes`) |
| active, sort_order | bool, int | The store lists active sizes by `sort_order` |
| process_profile_id, filament_profile_id | FK, nullable | (P2.9) `slicer_profile` this size is sliced with instead of the lithophane default; an active profile of that kind |

**printer**

| Column | Type | Notes |
|---|---|---|
| code | text, unique | For example `A1-01` |
| name, model, serial_no | text | Bambu Lab A1 to start |
| status | text | `free`, `busy`, `maintenance` |
| avg_watts | integer | Used for the electricity cost |
| purchase_cost, parts_budget, resale_value | numeric(12,2), default 0 | For the wear cost: what the printer cost, the expected spend on spare parts (nozzles, plates, belts, fans) over its life, and what it can be sold for at the end. Checks: each 0 or more, and `resale_value <= purchase_cost + parts_budget`. Owner-only in API responses |
| life_hours | integer, default 5000 | Expected print hours over the printer's life (placeholder; set the real figure). Check: more than 0 |
| active | boolean | |
| connection | text, default `none` | `none` or `bambu_lan` (read live by the printer bridge). Check: `bambu_lan` needs `host` and `serial_no` |
| host | text | LAN IP or host name of the printer |
| access_code_enc | text | The printer's LAN access code, encrypted (Fernet, key `PRINTER_CODE_KEY`). Never returned to staff; sent only to the bridge |

**filament_spool**

| Column | Type | Notes |
|---|---|---|
| material, colour, brand | text | PLA, PETG and so on |
| grams_initial, grams_left | numeric(8,2) | Left is reduced by batch usage |
| cost_per_kg | numeric(12,2) | Snapshot into the batch cost |
| opened_at | date | |

**print_batch**

A batch is one product's run toward a target quantity, printed in any number of print runs on the printers assigned to it (docs/04). Times, spools, the printer's report and the costs live on each run. Batches planned on one printer before #119 were moved onto runs by migration `production/0011`: planned ones lost their printer, printing ones kept their open run (still followed; the printer is not assigned), printed ones became `in_progress` (a run of a product with parts went to `needs_review` for its pieces), and QC'd ones became `closed` at the cost per good unit their lot was received at.

| Column | Type | Notes |
|---|---|---|
| batch_no | text, unique | `MSM-20261128-01`, the date then the day's number (highest so far + 1, retried if two batches are planned at once). Older batches keep `MSM-20261108-P1-01`, which also carried `P` + the printer's id |
| product_id | FK | One product per batch |
| qty_planned | integer | The target: how many complete products |
| qty_good, qty_rejected | integer | Set at close: complete products, and rejected pieces over all runs |
| status | text | `planned` → `in_progress` (first run started) → `closed`, or `cancelled` (checked) |
| cost_per_good_unit | numeric(12,2), nullable | Set at close: product cost + waste per product. The price suggestion takes it. Empty on lithophane batches (batch cost ÷ good units, so a late reject moves it) |
| started_at, ended_at | timestamptz | Set at close from the first run's start and the last run's end |

**printer_assignment** (P1.8)

| Column | Type | Notes |
|---|---|---|
| printer_id | FK, unique | A printer works for one batch at a time; assigning it again moves it |
| batch_id | FK | A batch can have several printers. Removed when the batch is closed or cancelled |
| slot_spools | jsonb, default `{}` | Which spool feeds each slicer filament number: `{"1": 12}`; copied onto each run |
| assigned_at | timestamptz | |
| assigned_by | FK | Staff user |

A printer cannot be assigned while it is inactive, in maintenance, or printing a run of another batch.

**print_run** (P1.8)

One print on one printer for one batch: started by the bridge's report or by hand. A printer has at most one run `printing` at a time. A job the bridge reports while a manual run is printing on that printer is linked to that run (its start time moves to the report), never a second run.

| Column | Type | Notes |
|---|---|---|
| batch_id, printer_id | FK | |
| status | text | `printing` → `needs_review` (a person must resolve names or figures) → `printed` → `qc_done`, or `cancelled`. A `printing` run has no outcome yet (checked) |
| outcome | text | `finished`, `failed` or `stopped`; empty while printing |
| started_at, ended_at | timestamptz | From the printer's reports, or the manual forms |
| job_name, job_file, plate | text, text, integer | The printer job and plate number |
| slot_spools | jsonb | The spools in use, copied from the assignment at start |
| objects | jsonb, default `[]` | The plate's objects from the sliced file: `[{"id": "17", "name": "DINO-01_Leg", "skipped": false}]` (the Django field is `objects_on_plate`, since `objects` is the model manager) |
| printer_report | jsonb, default `{}` | As on the batch above |
| wear_rate | numeric(16,4) | Copied from the printer at start |
| tariff | jsonb | The electricity tariff in force at start (its slots and rates), so a later tariff never changes the run |
| filament_cost, electricity_cost, wear_cost | numeric(12,2) | Snapshots, filled when the run ends |
| finished_by | text | `manual` or `printer` |

**print_run_line** (P1.8)

| Column | Type | Notes |
|---|---|---|
| run_id | FK | |
| part_id | FK, nullable | Empty until the object name is matched or resolved; always empty on an implicit line |
| implicit | boolean | True for a product without parts (the whole product): such a line never needs a part. A run is complete when every line has a part or is implicit |
| object_name | text | The name on the plate, kept for review |
| qty_printed, qty_skipped | integer | Pieces on the plate, and pieces skipped on the printer |
| qty_good, qty_rejected | integer | Set at QC of the run |
| cost | numeric(12,2) | The run's cost shared to this line when the run reaches `printed` ("Cost snapshot" below) |
| unit_cost | numeric(12,2) | `cost / qty_printed`: the cost of one piece |

**print_run_spool_usage** (P1.8)

| Column | Type | Notes |
|---|---|---|
| run_id, spool_id | FK | Unique together |
| grams_used | numeric(8,2) | From the printer's figures or the finish form |

**bridge**

| Column | Type | Notes |
|---|---|---|
| name | text, unique | For example `shop-pc` |
| token_hash | text, unique | SHA-256 of the bridge token; the token itself is shown once by `create_bridge` |
| active | boolean | An inactive bridge is refused |
| last_seen_at | timestamptz | Last call from the bridge |

**printer_live_status**

| Column | Type | Notes |
|---|---|---|
| printer_id | FK, unique | One row per printer: only the latest report is kept |
| bridge_id | FK, nullable | Which bridge sent it |
| state | text | `idle`, `preparing`, `printing`, `paused`, `finished`, `failed`, `unknown` |
| job_name, job_file | text | The print job on the printer |
| progress_pct | smallint, nullable | 0 to 100 |
| layer, total_layers, remaining_min | integer, nullable | |
| nozzle_temp, bed_temp | numeric(5,1), nullable | °C |
| error_code | text | The printer's error, if any |
| objects, skipped_objects | jsonb, nullable; jsonb default `[]` | (P1.8) The plate's objects from the sliced file (`[{"id", "name"}]`; null until the bridge has read the file for the job, so an unknown plate is never taken for an empty one; the Django field is `objects_on_plate`) and the ids skipped on the printer or in the file. Shown in the printer's `live` block |
| estimate_minutes | integer, nullable | Print time from the sliced file |
| estimate_grams | jsonb | Grams per filament slot from the sliced file, e.g. `{"1": "88.50"}` |
| reported_at | timestamptz | The bridge's time of the report; an older report than the stored one is ignored |
| received_at | timestamptz | When the Ops core stored it; the printer is shown offline when this is more than `PRINTER_ONLINE_SECONDS` (60) old |

A run moves to `qc_done` only when, for every line, `qty_good + qty_rejected` equals the pieces printed minus the pieces skipped; QC moves no stock. A batch is closed only when none of its runs is printing, waiting for review or waiting for QC. Closing creates the product's stock lot from the complete products and puts the good leftover parts into parts stock (next section). A batch can be cancelled only while none of its runs is printing, printed or QC'd (409 `has_runs`); after that it is closed, and what was printed is counted there. The dashboard's reject rate per printer counts pieces: rejected / (good + rejected) over `print_run_line`, grouped by the run's printer. A lithophane batch is checked unit by unit instead: its runs are not QC'd one by one (they stay `printed`), its units move to `printing` when its first run starts, and unit QC (`/batches/{id}/qc/` with `rejected_units`) marks each unit `qc_done` or `rejected`, takes the two counts from them, moves the batch's runs to `qc_done` and closes the batch. **No stock lot is created** (made-to-order units are never stock).

### Slicer profiles (P2.9)

Slicing settings are named, versioned presets like Bambu Studio's, so print quality can be tuned without a deploy and every price and print file says which settings made it.

**slicer_profile** (#237)

| Column | Type | Notes |
|---|---|---|
| name | text, unique in any case | For example `Lithophane 0.12 mm`. The three lithophanes slice with are never renamed or made inactive |
| kind | text | `machine`, `process`, `filament` |
| base_preset | text | The flattened preset it starts from: a file in `backend/apps/production/slicer_profiles/` (a copy of `slicer/profiles/`, kept identical by a test) |
| active | boolean, default true | An inactive profile is never sliced with: slicing fails with `slicer_profile_missing` |
| current_id | FK, nullable | Its latest `slicer_profile_version`: what new slices use |

**slicer_profile_version** (#237): one saved state of a profile; never changed or deleted (the model refuses it, bulk writes included). A base preset file is never edited in place either: a changed preset gets a new file name.

| Column | Type | Notes |
|---|---|---|
| profile_id | FK | |
| number | integer ≥ 1 | 1, 2, … per profile (unique together with `profile_id`) |
| overrides | jsonb | Only the keys changed from the base preset |
| settings | jsonb | The base preset with the overrides on top: the file the slicer CLI loads |
| note | text | Why it changed |
| created_by | FK, nullable | |
| created_at | timestamptz | |

An edit saves the next version (overrides always apply to the base preset, not to the previous version) and moves `current_id`; it is audited as an `update` of the profile. Quotes, design slices and lithophane units record the versions in `slice_profiles`, so an edit never changes a price already quoted or a print file already made. The migration seeds the presets used before (`Bambu Lab A1 0.4 nozzle`, `Lithophane 0.12 mm`, `PLA Basic`) as version 1 with no overrides, so lithophane prices did not change. **Which profiles slice what (#239):** a product type's defaults are system `setting` rows holding a profile id: `slicer_machine_profile` (one machine for now), `lithophane_process_profile`, `lithophane_filament_profile`, `honeycomb_process_profile`, `honeycomb_filament_profile`, `honeycomb_white_filament_profile` (#309: the white part of line art; a migration seeds "Matte white PLA" as it). They are read and changed through `/slicer-profiles/defaults/`, not the Settings page. A size's own `process_profile_id` / `filament_profile_id` (and a honeycomb frame's `white_filament_profile_id`) wins over the default. A migration points the machine and lithophane defaults at the seeded profiles; the honeycomb ones stay empty until its profiles exist. A missing or inactive profile fails the slice with `slicer_profile_missing`, and a profile a default, a lithophane size or a honeycomb frame size uses cannot be made inactive (`profile_in_use`). Only the exact slice (the final price, design slices, test slices) follows the profiles. The instant estimate and the "from" prices come from the fitted `lithophane_*` settings ("Lithophane estimate" below), so after a profile change that moves grams or minutes, re-fit them (`calibrate_estimate`, #241). A quote already priced keeps its price and its recorded versions.

**slicer_profile_import** (#238): a Bambu Studio user preset uploaded to become a profile.

| Column | Type | Notes |
|---|---|---|
| name, kind | text | The profile to make (`process` or `filament`) |
| preset | jsonb | The uploaded file as it was |
| status | text | `pending`, `done`, `failed` (`failure_reason`) |
| dropped_keys | jsonb | `[{"key", "reason"}]`: settings left out of the profile, because the base preset has not got them or their value was refused |
| profile_id | FK, nullable | The profile made |
| created_by | FK, nullable | |

The slicer worker resolves the preset's `inherits` chain against the slicer's own system presets, keeps only the settings that differ from the bundled base preset of its kind, and saves those as version 1's overrides.

## Inventory and stock ledger

Stock is never edited directly. Every change is a row in `stock_movement`, and the cached numbers on `stock_lot` are updated in the same database transaction.

**stock_lot**

| Column | Type | Notes |
|---|---|---|
| product_id | FK | |
| batch_id | FK, nullable | Source batch; empty for opening stock or adjustments |
| on_hand | integer | Cached; physical units in the lot |
| reserved | integer | Cached; units promised to open orders |
| location | text | Shelf or box label |
| unit_cost | numeric(12,2) | Product cost of one unit, used for margin reports. From P1.8 without waste (reported on its own, "Cost snapshot"); lots made before P1.8 hold the cost per good unit, rejects included |

Available stock for a product is the sum of `on_hand - reserved` across its lots.

**stock_movement** (append-only, never updated or deleted)

| Column | Type | Notes |
|---|---|---|
| lot_id | FK | |
| movement_type | text | `batch_in`, `reserve`, `release`, `ship_out`, `return_in`, `adjust` |
| qty | integer | Signed for adjust; positive for the others |
| order_item_id | FK, nullable | Set for reserve, release, ship_out, return_in |
| reason | text | Required for adjust |
| actor_id | FK | Staff user who caused it |
| occurred_at | timestamptz | |

**stock_reservation**

| Column | Type | Notes |
|---|---|---|
| order_item_id, lot_id | FK | |
| qty | integer | |
| status | text | `active`, `shipped`, `released` |

**How the movements change a lot**

| Movement | on_hand | reserved |
|---|---|---|
| batch_in | + qty | no change |
| reserve | no change | + qty |
| release | no change | - qty |
| ship_out | - qty | - qty |
| return_in | + qty | no change |
| adjust | + or - qty | no change |

**part_stock_lot** (P1.8)

Good parts left over when a batch closes, kept for the next batch of the same product. Separate from `stock_lot`, so parts never count as sellable stock or get reserved by orders.

| Column | Type | Notes |
|---|---|---|
| part_id | FK | |
| batch_id | FK, nullable | The batch that printed them |
| on_hand | integer | Cached; `>= 0` |
| unit_cost | numeric(12,2) | The part's average piece cost over the batch's good pieces ("Cost snapshot") |

**part_stock_movement** (append-only)

| Column | Type | Notes |
|---|---|---|
| lot_id | FK | |
| movement_type | text | `parts_in` (batch close), `parts_used` (another batch's close, oldest lot first), `scrap` (damaged; counts as waste), `adjust` |
| qty | integer | Signed for adjust; positive for the others |
| batch_id | FK, nullable | The batch that put the parts in or used them |
| reason | text | Required for scrap and adjust |
| actor_id | FK | |
| occurred_at | timestamptz | |

A nightly check recomputes each lot (product and part lots) from its movements and raises an alert if the cached numbers differ (`check_stock_ledger`, 01:30 IST in Celery beat; also a management command that exits 1 on a mismatch). The last result is kept in the system setting row `ledger_check_last` (time, count, lot ids, part lot ids; not Owner-editable) and shown on the dashboard.

## Orders, customers and channels

**channel**

| Column | Type | Notes |
|---|---|---|
| code | text, unique | `amazon`, `flipkart`, `whatsapp`, `website` (the own store) |
| kind | text | `marketplace`, `store`, `whatsapp` |
| commission_pct | numeric(5,2) | 0 to 100 (validated on the model, so the API and the admin share the rule); used in the cost and price calculation |
| active | boolean | |

The migrations seed `amazon`, `flipkart` and `whatsapp` at 0 %, and `website` (kind `store`) at 2 %, Razorpay's standard fee; all are editable in Channels.

**channel_listing**

| Column | Type | Notes |
|---|---|---|
| product_id, channel_id | FK | Unique together |
| external_id | text | ASIN, FSN or store product id |
| price | numeric(12,2) | Channel selling price |
| qty_pushed | integer | Last stock figure sent to the channel |
| last_synced_at | timestamptz | |

**customer**

| Column | Type | Notes |
|---|---|---|
| name | text | |
| phone, email | text | Optional; marketplaces may give neither |
| address_json | jsonb | Shipping address as received. The admin panel writes `line1`, `line2`, `city`, `state`, `pincode` (only the lines filled in) |
| source_channel_id | FK | Where we first saw them |
| store_account_id | FK store_account, null | The store account whose orders these are (#337). One account has a row per ship-to it ordered to (an order keeps the details it was placed with: once a customer has orders, only `active` changes, and new contact details or a new address are a new customer row, #352); website customers from before the account are linked by their verified email at its first sign-in. Staff see only whether a customer has one |

Customers are separate from staff logins. A store account (#337, "Store customer accounts" below) links to it through `store_account_id`.

**sales_order**

| Column | Type | Notes |
|---|---|---|
| order_no | text, unique | Our number, for example `MST-10231` |
| channel_id | FK | |
| channel_order_ref | text | Unique together with channel_id, so imports never duplicate |
| customer_id | FK | |
| status | text | `new`, `confirmed`, `in_production`, `ready`, `shipped`, `delivered`, `cancelled`, `returned` |
| subtotal, shipping_fee, gst_amount, total | numeric(12,2) | |
| payment_status | text | `pending`, `paid`, `refunded`, `cod` |
| placed_at | timestamptz | |
| payment_ref | text | Online payments (website): the Razorpay order id. Unique when set; blank for other orders |
| payment_id | text | The Razorpay payment id, once paid |
| paid_at | timestamptz, nullable | When the online payment was captured |
| public_token | uuid, unique | The customer's link to the order status page; never the guessable order number |

**order_item**

| Column | Type | Notes |
|---|---|---|
| order_id, product_id | FK | |
| qty | integer | |
| unit_price | numeric(12,2) | Snapshot at order time |
| gst_rate | numeric(5,2) | Snapshot |
| unit_cost | numeric(12,2) | Snapshot at ship time, for margin reports: from the lot for stock items; for made-to-order (lithophane) items, the average cost per good unit of the batches that printed their units. A failed print that was reprinted stays a cost of its own batch, not of the shipped unit |
| store_quote_id | FK, nullable | The `lithophane_quote` the item was bought from (website); kept while the order exists |
| honeycomb_quote_id | FK, nullable | (P2.10) The `honeycomb_quote` the item was bought from; an item has at most one of the two quotes |

Order numbers are `MST-<n>`, sequential from `MST-10001`. A WhatsApp order entered without a reference uses its order number as `channel_order_ref`.

Prices are entered GST-exclusive (a store quote's price includes `store_gst_pct`; the store order issue records it so GST is not added twice). `unit_price` defaults to the channel listing price, else the product base price; `gst_rate` defaults to 0. `subtotal` = Σ qty × unit_price; `gst_amount` = Σ qty × unit_price × gst_rate / 100 (each line rounded to 0.01); `total` = subtotal + shipping_fee + gst_amount.

An order is `ready` when every item is reserved from stock or, for custom items, has an approved lithophane unit that has been printed and passed QC.

Payment fields: `payment_mode` (`""`, `offline`, `razorpay`) says how a website order is to be paid and is fixed when it is placed (`store_payment_mode` then); `payment_method` (`""`, `razorpay`, `upi`, `bank`, `cash`, `other`) says how it was paid: `razorpay` from the webhook, the others when staff record a payment taken outside the app (`payment_id` then `manual:<reference>`). Both are checked by constraints. Website orders placed before #234 were all placed for Razorpay (backfilled). The nightly unpaid cancel gives `razorpay` orders 24 hours and `offline` ones `store_offline_unpaid_days` (default 7; 0 never cancels).

On confirm, a custom (unit-tracked) item gets one `lithophane_unit` per qty, status `awaiting_photo`, and no stock is reserved for it. A website item (`store_quote` set) gets `approved` units instead: each takes its own copy of the quote's photo, preview and sliced print file (`lithophane/<unit_code>/`), its `params`, size name and consent time, with `approved_at` = the order's `paid_at`; the quote then lets go of its photo and preview (deleted after commit) and keeps the model and sliced file for the printer. When the photo purge below deletes a unit's photo and no other unit of that quote still has one, the quote's remaining files (model, sliced file) are deleted too: the model is the photo in relief. While any custom item has fewer `qc_done` units than its qty, the order is `in_production`. An order can no longer be cancelled once one of its units is `printing`, `qc_done` or `rejected` (`409 units_in_production`).

## Shipping and lithophane

**shipment**

| Column | Type | Notes |
|---|---|---|
| order_id | FK | One order can have more than one shipment |
| carrier | text | From the aggregator |
| awb | text, unique | Tracking number |
| label_key | text | S3 key of the label PDF |
| status | text | `created`, `picked_up`, `in_transit`, `delivered`, `rto`, `lost` |
| shipped_at, delivered_at | timestamptz | |

**shipment_event** (append-only)

| Column | Type | Notes |
|---|---|---|
| shipment_id | FK | |
| status, location | text | As reported by the carrier |
| occurred_at | timestamptz | |
| raw_json | jsonb | Original webhook payload |

**lithophane_unit** (one row per custom unit)

| Column | Type | Notes |
|---|---|---|
| order_item_id | FK | |
| unit_code | text, unique | Printed on the back: `LP-` and at least 4 digits, one more than the highest so far, for example `LP-0108` |
| photo_key | text | S3 key of the customer's photo |
| consent_at | timestamptz | When the customer agreed to us using the photo for this order |
| size | text | For example `15x20cm` |
| preview_key | text | S3 key of the preview image sent on WhatsApp |
| approved_at | timestamptz | Set when the customer replies OK |
| status | text | `awaiting_photo`, `preview_sent`, `approved`, `printing`, `qc_done`, `rejected` |
| batch_id | FK, nullable | Batch that printed it |
| photo_deleted_at | timestamptz | Photo is deleted after delivery and the return window |
| quote_id | FK, nullable | The `lithophane_quote` of a website order: its model and sliced file |
| params | jsonb | A copy of the quote's params as the customer set them on the website (crop, brightness, contrast) and the `thickness` the model was built with (recorded at the slice); empty for WhatsApp orders |
| print_file_key | text | A web unit's own copy of the sliced print file, `lithophane/<unit_code>/<unit_code>.gcode.3mf` (no quote token in its link); deleted with the photo |
| slice_profiles | jsonb | The `slicer_profile_version` ids its print file was sliced with, from the quote (or the design slice); empty for WhatsApp orders |

Customer photos are personal data (DPDP Act 2023): they are kept only as long as the order needs them. A nightly job (`purge_lithophane_photos`, 04:00 IST; also a management command) deletes the photo **and the preview made from it** and stamps `photo_deleted_at`: for a cancelled order right away; for a delivered order (even one returned later) `lithophane_return_window_days` (setting, default 7) after the delivery; for an order that was never delivered because every parcel came back or was lost (RTO or lost, whether recorded by staff or only by the carrier webhook), one window after the last parcel reached that state. A setting that is not a whole number of days raises an Owner alert and the default is used, so photos are never kept by mistake. A file that cannot be deleted raises an Owner alert and is retried the next night.

**store_showcase** (P2.12, `store` app; #300): a card in the store home page's "More from the workshop" row (custom printables, product lines coming soon). Made inactive, never deleted.

| Column | Type | Notes |
|---|---|---|
| title, text | text (80, 300) | Shown on the card; the title is needed |
| image_key, image_pending_key | text | Storage keys under `store/showcase/<id>/`; never returned, links only. The picture is uploaded in two steps (pending, then confirmed) |
| link | text (200) | A path in the store (`/photo/honeycomb`), or empty for no link: `/` then letters, digits and `-._~/?=&%#` only, never `//` (the API and a check constraint), so it can never lead to another site |
| badge | text | `none`, `new` or `coming_soon` |
| sort, active | int, bool | Position (1, 2, … first, 0 = none, after them); only active cards show |

**lithophane_quote** (P2.3, `store` app): one customer's web quote, from the photo upload to the order.

| Column | Type | Notes |
|---|---|---|
| token | uuid, unique | Random (UUID4); the only id a customer ever sees or sends |
| size_id | FK | The `lithophane_size` quoted |
| design_id | FK, nullable | A ready-made design (P2.6) instead of the customer's photo: the order's product. Such a quote is `ready` at once, with copies of the design's artwork and print file |
| params | jsonb | Crop, brightness and contrast as the customer set them |
| is_test | bool | A staff test slice of a size (sample photo, no customer); never served on customer endpoints |
| photo_key, preview_key, stl_key, sliced_3mf_key | text | Storage keys of the cropped photo, the preview render, the model and the sliced file. After submit, those that exist live under `store/quotes/<token>/checked/`, where no upload link points (the preview is optional; the model and sliced file exist once a slice succeeded) |
| est_volume_mm3, est_detail_mm | numeric | What the browser measured (the instant estimate's input) |
| est_grams, est_minutes, est_price | numeric, int, numeric | The instant estimate |
| final_grams, final_minutes, final_price | numeric, int, numeric | From the real slice |
| status | text | `awaiting_upload`, `slicing`, `ready`, `failed`, `expired`, `ordered` |
| failure_reason | text | Why slicing failed; for staff and logs only, never shown to the customer |
| consent_at | timestamptz | The customer agreed to us using the photo for this order |
| price_accepted_at | timestamptz | The customer accepted the final price (needed when it is more than 10 % above the estimate) |
| slice_started_at | timestamptz | When the slicer worker began, so time in the queue is not taken for a stuck slice |
| slice_profiles | jsonb | The `slicer_profile_version` ids of the exact slice: `{"machine", "process", "filament"}`; a design quote copies its design slice's |
| price_steps | jsonb | (#334) The price steps (`quote_price`: filament, electricity, printer wear, frame print, components, … rounding, suggested_price) as strings, saved by the final slice; a design quote copies its design slice's or worked out again; `{}` before #334. The order page shows them to the Owner |
| expires_at | timestamptz | 7 days after the quote; index with `status` for the purge job |

A quote with `is_test` is a **staff test slice** of a size (`POST /lithophane-sizes/{id}/test-slice/`): it uses the bundled sample photo, no customer, and `consent_at` is simply its creation time. Customer endpoints answer 404 for its token; it expires and is purged like any quote.

Check constraints: a valid status; amounts and prices not negative; `ready` and `ordered` need the three final figures; `ordered` needs `price_accepted_at` and `consent_at`; `failed` needs a `failure_reason`.

Privacy (DPDP Act 2023): a quote that never becomes an order is deleted with its photo, preview, model and sliced file when it **expires** (7 days), by the nightly `purge_store_quotes` (04:15 IST), once an upload link handed out before expiry can no longer be live (`STORAGE_LINK_SECONDS` later): every stored key and every key an upload link could have written is deleted, the keys are blanked, the quote is `expired`, and an audit row is written. Each quote has its own transaction; a file that cannot be deleted keeps its keys, raises an Owner alert and is retried the next night. When a quote is ordered, its photo belongs to the lithophane unit and follows the unit's retention rule above. A website order still unpaid 24 hours after it was placed is cancelled by the nightly `cancel_unpaid_store_orders` (04:00 IST); the quote of any cancelled website order that has no lithophane unit (unpaid, or refunded before production; by that job or by staff) is set back to `expired` with `expires_at` = now + 3 days, so this purge deletes its files after a grace for late payments. Django admin shows quotes read-only and never shows the storage keys.

### Lithophane geometry

How a photo becomes a flat lithophane panel (phase 2). The browser preview (TypeScript) and the server (`production/lithophane_geometry.py`, used for the slice) both follow this spec. The parity fixtures in `backend/apps/production/tests/fixtures/lithophane/` (`expected.json`) keep them within 1 % on volume.

**Parameters** (from the size, with defaults): `width_mm`, `height_mm`, `min_mm` 0.8, `max_mm` 3.0, `border_mm` 3.0, `brightness` 0 (−1..1), `contrast` 1 (0..4). Pixel size `mm_per_px`: **0.4** in production (the nozzle width; finer only slows slicing, see `slicer/README.md`).

Rounding: `round(x)` below always means `floor(x + 0.5)` (JavaScript's `Math.round`), never banker's rounding.

1. **Orient and crop:** apply the photo's EXIF orientation, then centre-crop it to `width_mm / height_mm`. Transparent areas are composited onto white; 16-bit photos are scaled to 8 bits (`value / 257`), not clipped.
2. **Grid:** `nx = max(2, round(width_mm / mm_per_px))` cells across and `ny` likewise down. Thickness is sampled at the `(nx + 1) × (ny + 1)` **vertices**, so the panel is exactly `width_mm × height_mm`. The photo is resampled to that vertex grid (the server uses Lanczos). Row 0 is the top of the picture.
3. **Luma:** grayscale `0..1`, then `luma = clamp((luma − 0.5) × contrast + 0.5 + brightness, 0, 1)`.
4. **Thickness:** `t = min_mm + (1 − luma) × (max_mm − min_mm)`. Dark is thick, so less light passes.
5. **Border:** `bx = round(border_mm / (width_mm / nx))` and `by` likewise. The first and last `bx + 1` vertex columns and `by + 1` vertex rows are set to `max_mm` (nothing when `bx`, or `by`, is 0).
6. **Mesh:** each cell with corners `a` (top-left), `b` (top-right), `c` (bottom-left), `d` (bottom-right) is split into triangles `(a, c, b)` and `(b, c, d)`.
   - The relief is on top (+Z) and the back is flat at Z = 0, joined by side walls along the outline.
   - Seen from the relief side, the picture reads the right way round.
   - For printing, the panel stands on its bottom edge: picture height along +Z, relief facing −Y.

**Stats** (what the estimate uses):
- `volume_mm3`: the volume of that mesh, `Σ cells (area / 2) × ((a + b + c) / 3 + (b + c + d) / 3)`, where `area = (width_mm / nx) × (height_mm / ny)`. It equals the STL's volume exactly.
- `max_thickness`: the largest vertex thickness.
- `footprint`: `[width_mm, height_mm]`.
- `detail_mm`: `Σ |t[row][i+1] − t[row][i]|` over every vertex row, border included. It is the image-detail term of the print-time estimate (`slicer/README.md`). It depends on `mm_per_px`, so it is always computed at the production pixel size.

Refused: photos over 40 megapixels, unreadable or floating-point images, and impossible parameters: non-finite numbers, a side over 256 mm (the A1's build volume), `min_mm ≥ max_mm`, a border that leaves no picture, or a pixel size that makes more than 4 million vertices.

Printing is blocked until `approved_at` is set. A rejected unit goes back to `printing` through a new batch, and the old rejected print is counted in that batch's rejects. A unit that passed QC but is found faulty later (`POST /lithophane/{id}/reject/`) moves one from its batch's `qty_good` to `qty_rejected`, so the batch's cost per good unit stays right.

## System tables

**setting**

| Column | Type | Notes |
|---|---|---|
| key | text, unique | For example `profit_pct`, `min_profit_per_unit`, `packing_cost`, `own_time_per_unit` (the electricity rate moves to `electricity_tariff` in P1.8) |
| value | text | Parsed by the app; typed per key |
| updated_by | FK | Staff user |

Changing a setting never rewrites old batches, because batches keep their own snapshots. Besides the Owner's keys the table also holds system rows written by jobs (for example `ledger_check_last`); those are not listed or editable through `/settings/`.

**electricity_tariff** (P1.8)

| Column | Type | Notes |
|---|---|---|
| effective_from | date, unique | The tariff applies to runs that start on or after this day (IST) until the next tariff's day |
| note | text | For example `KSEB ToD 2026` |

A tariff that has started is never edited; a rate change is a new tariff, from tomorrow or a later day (400 `tariff_in_past` otherwise), so prints already costed keep their rates. Rates are 0 to 100000 with at most 2 decimals. The first tariff is seeded from the old `electricity_rate_per_kwh` setting as one whole-day slot, effective from 2000-01-01 so it covers every older batch, and old costs do not move.

**tariff_slot** (P1.8)

| Column | Type | Notes |
|---|---|---|
| tariff_id | FK | |
| start_time, end_time | time | IST. A slot may cross midnight (22:00 to 06:00). A single slot with `start_time = end_time` is the whole day. A tariff's slots cover all 24 hours with no gap and no overlap |
| rate_per_kwh | numeric(8,2) | Rupees |

Example (KSEB time of day): 06:00–18:00 normal, 18:00–22:00 peak, 22:00–06:00 off-peak, each with its own rate.

**audit_log** (append-only)

| Column | Type | Notes |
|---|---|---|
| actor_id | FK, nullable | Empty for system jobs |
| action | text | `create`, `update`, `delete`, `login`, `adjust_stock` |
| table_name, row_id | text | What changed |
| before_json, after_json | jsonb | Changed fields only |
| occurred_at | timestamptz | |

**idempotency_key** (replays of action calls, kept 24 hours)

| Column | Type | Notes |
|---|---|---|
| user_id | FK | Keys are per user; unique together with key |
| key | text | The `Idempotency-Key` header, at most 100 characters |
| method, path | text | The request it was used for |
| request_hash | text | sha256 of method, path, sorted query and body; a different request under the same key is refused |
| response_status, response_body, response_headers | integer, jsonb, jsonb | The stored 2xx response (headers: `Location`). Empty while the first call is still running: the key is claimed before the action runs. Errors are never stored |
| created_at | timestamptz | Rows older than 24 hours are ignored and purged daily |

**sync_event** (marketplace and carrier imports)

| Column | Type | Notes |
|---|---|---|
| source | text | `amazon`, `flipkart`, `shiprocket` |
| external_id | text | Order or shipment id from the source; unique together with source |
| payload_json | jsonb | Raw data received |
| status | text | `received`, `applied`, `failed` |
| error | text | Filled on failure |
| received_at | timestamptz | |

Before any import is applied, the app looks up (source, external_id). If it exists and is `applied`, the event is skipped, so a retry or a repeated webhook cannot create a duplicate order.

## Cost snapshot and suggested price

The cost of a print run is fixed when the run ends, using the spools, the tariff and the wear rate copied at its start.

| Step | Formula |
|---|---|
| Filament cost | sum over spools of `grams_used / 1000 x cost_per_kg` |
| Electricity cost | `avg_watts / 1000 x` the sum over the run's hours of each hour's slot rate: the run's time is split by the tariff's slots in IST. Example: 17:00 to 19:30 on a 06–18 normal, 18–22 peak tariff is 1 h at the normal rate plus 1.5 h at the peak rate |
| Wear rate | `(purchase_cost + parts_budget - resale_value) / life_hours` of the printer, copied at start |
| Wear cost | `(ended_at - started_at) in hours x wear_rate` |
| Run cost | filament cost + electricity cost + wear cost |
| Line cost | when the run reaches `printed` (every line has a part), the run cost is shared between its lines by `part weight_g x qty_printed` (by `qty_printed` when the weights are 0); rounding goes to the last line, so the lines add up to the run cost. A run without lines, or with no pieces, keeps its cost on the run |
| Piece cost | line cost / `qty_printed` (`print_run_line.unit_cost`), skipped pieces included |
| Part cost in a batch | the average piece cost of a part over the batch's good pieces: `sum(unit_cost x qty_good) / sum(qty_good)` over its lines on runs that did not fail. Pieces of one part are alike, so the products and the leftovers get the same average |
| Run waste | a `failed` or `stopped` run: its whole cost (its lines are not counted again). Any other run: its rejected and skipped pieces at their piece cost |
| Batch waste | the sum of its runs' waste. Scrapped parts stock is not charged to a batch; it appears only in the waste report, on the day it is scrapped (at its lot cost) |
| Product cost | the sum, over the parts, of `qty_per_product x` the part cost: this batch's good pieces first, then parts from parts stock at their lot cost. Stored as the lot's `unit_cost` |
| Waste per product | batch waste / complete products |
| Cost per good unit | product cost + waste per product, so rejects and failed runs are still paid for by what is sold. A batch with no complete product has no cost per good unit: the price lookup skips it and its waste is only reported |
| Lithophane | a unit's cost is the batch's run cost / units printed; rejected units at that cost are waste |

Batches printed before P1.8 get one backfilled run each: their start, end, spools and costs, the batch's `electricity_rate` as a whole-day tariff, and one implicit line with `qty_printed` = the planned quantity (good + rejected once QC'd) and the batch's QC counts (none for a product with parts: the old path did not say which parts were printed). The formulas above then give the same cost per good unit as before (run cost / good).

| Full unit cost | cost per good unit + extra flat wear (`wear_per_unit`) + packing + own time |
| Cost to cover | full unit cost + `shipping_cost_per_unit` |
| Profit | the larger of cost to cover x `profit_pct` / 100 and `min_profit_per_unit` (default ₹100; 0 turns the floor off), so a cheap item still earns a set amount |
| Raw price | (cost to cover + profit) / (1 - c x (1 + g)), with c = `channel.commission_pct` / 100 and g = `gst_on_fees_pct` / 100 |
| Commission | suggested price x c: the channel takes a share of the price the product sells at (that is why the raw price is grossed up rather than adding a percentage of cost) |
| GST on commission | commission x g (marketplaces charge GST on their fees) |
| Suggested price | raw price rounded **up** to the next whole number ending in `price_ending` (for example 103.44 to 109) |
| Rounding | suggested price - (full unit cost + shipping + profit + commission + GST on commission): the real extra kept after fees, so the shown steps add up exactly |

Cost per good unit comes from the product's latest `closed` (before P1.8: `qc_done`) batch with complete products; without one the answer is `409 no_cost_data`. If c x (1 + g) is 1 or more the answer is `409 fees_too_high`; a setting that is not a valid non-negative number (or a `price_ending` that is not one digit) gives `409 invalid_setting`. Printer wear is charged per print hour inside the batch cost; `wear_per_unit` is an optional flat extra per unit (default 0, so wear is not counted twice). Extra wear, packing, own time and shipping are settings: `wear_per_unit`, `packing_cost`, `own_time_per_unit`, `shipping_cost_per_unit`. Suggested channel prices are GST-exclusive like order prices: output GST on the sale is added on the order (`order_item.gst_rate`), not here. Store quotes are the exception: their price **includes** `store_gst_pct` (next section), so an order line made from a quote records that rate as already included and never adds GST on top. The rounding step can come out at −0.01 when the raw price already ends in the price ending, because each fee is rounded on its own.

### Lithophane estimate

The instant estimate turns a panel's geometry stats (see "Lithophane geometry") into grams and minutes without slicing (`production.services.estimate_lithophane`). The panel prints standing, so its picture height is the print height.

| Step | Formula |
|---|---|
| Grams | `volume_mm3 / 1000 x lithophane_density x lithophane_flow_factor` |
| Layers | `ceil(height_mm / lithophane_layer_mm)` |
| Minutes | `a + b x grams + c x layers + d x detail_mm` (settings `lithophane_minutes_a` … `_d`), rounded, at least 1 |

Inputs above a real panel's size (volume over 655,360 mm³, height over 256 mm, detail over 10,000,000 mm) are refused with `400 validation_error`.

The defaults were fitted on 23 real slices (`slicer/README.md`, "Production fit"): grams within 0.5 % and minutes within 8.5 % on average. The image-detail term matters: a busy photo prints much slower than a smooth one of the same weight. These are "precise" settings, stored to 6 decimal places. The coefficients may be negative, and each has a range in `SETTING_RULES`; a stored value outside it gives `409 invalid_setting`. **Recalibration (#241):** the estimate follows the profiles only through these fitted settings. After a change to a default print profile that moves grams or minutes, run `python manage.py calibrate_estimate lithophane` where the slicer is (the slicer worker). It slices a fixed set of panels (`backend/apps/production/calibration/`: the store's sample portrait and three patterns, 10 panels from 80×80 to 200×250 mm) with the current default profiles, fits flow and `a`–`d` the same way as the spike, takes the density and layer height from the profiles, and saves them like an Owner edit (audited). It saves nothing when fewer than 6 panels slice or a value falls outside its range; `--dry-run` only shows the fit. The system setting `lithophane_calibration` records when, the profile versions used, and the estimate's error on the set. The Settings page warns when the default profiles' versions differ from the recorded ones (`GET /settings/calibration/`). A migration records the seeded versions, since the defaults above were fitted on them. Per-size profile choices are not part of the check: the estimate is one formula for every size, and the final price always comes from the real slice.

Honeycomb estimate settings (#243; docs/honeycomb.md "Instant estimate inputs"): `honeycomb_grams_lattice`, `honeycomb_grams_frame` and `honeycomb_minutes_a` to `_c` ("precise", 6 places), fitted on 17 sliced builds with the seeded honeycomb print profiles.

Line-art settings (#309): `honeycomb_ams_minutes` (20) and `honeycomb_ams_purge_g` (15) are added per plate of a two-colour piece (a two-panel piece has two), both in the estimate and to the sliced figures, for the AMS colour changes and the purged filament. A line-art quote records the white filament version in `slice_profiles` as `filament_white`.

Other store settings: `lithophane_cost_per_kg` (filament price for quotes), `store_pricing_printer` (below), and `lithophane_turnaround_days` (default 7, 1–90: days from payment to dispatch, shown in the store; it does not change the price). `design_print_days` (default 7, 1–90, #361): a ready-made design out of stock in the chosen frame is printed to order, and the store says it ships within this many days.

Production setting (#373): `production_batch_mode`, `auto` (the default: made-to-order units go on a planned batch of their order line as soon as they can be printed; docs/04 "Batches for orders") or `manual` (staff plan every batch).

Store product settings (#385): `store_line_status` (default `on_sale`), `store_honeycomb_status`, `store_duo_status` and `store_lithophane_status` (default `researching`): whether customers can order that product from their photo. `researching` hides it from the store while staff test it; its frames or sizes stay active, because ready-made designs are sold at them.

Store payment settings: `store_payment_mode` (`offline`, the default: website orders are placed without payment and the money is collected outside the app, on WhatsApp or Instagram; `razorpay`: customers pay online at checkout), `store_contact_whatsapp` and `store_contact_instagram` (shown to customers to arrange payment; may be empty), and `store_offline_unpaid_days` (default 7, 0–90; 0 never cancels: how long an offline order may stay unpaid).

A quote is priced with `sales.services.quote_price(grams, minutes, parts)`:
- **Inputs:** `price_from_estimate` (next section) on the active `store` channel, with the printer in `store_pricing_printer` (its watts and wear) and filament at `lithophane_cost_per_kg`, priced as if printing started now. `parts` is the lithophane size or honeycomb frame: its bill of materials gives `frame_print` (`printed_cost`) and `components` (`components_cost`), see "bom_line".
- **Not configured:** a missing or inactive printer, or a missing or inactive `website` channel, gives `409 store_not_configured`. Quotes are priced on that channel's commission, whatever other store channels exist.
- **Final quote:** the same function prices it from the real slice's grams and minutes.

### Price from an estimate (store quotes)

A made-to-order store item (a lithophane quote) has no batch yet, so its cost comes from the slicer's (or the instant estimate's) grams and minutes, costed the way a run is. `sales.services.price_from_estimate` uses the same code as finished runs for electricity and wear (`production.services.time_costs`), and the same tail as the suggested price.

| Step | Formula |
|---|---|
| Filament | `grams / 1000 x cost_per_kg` |
| Electricity | the tariff in force at the start (now, by default) over `minutes`, at the printer's `avg_watts`, split by slot like a run |
| Printer wear | `minutes / 60 x` the printer's wear rate |
| Frame print | the printed parts of the size's or frame's bill of materials (`bom_line`, e.g. the photo frame), each costed like a print (#319, #320) |
| Components | the bought parts of its bill of materials (LED strip, USB port, switch; #318, #320) |
| Full unit cost | filament + electricity + printer wear + frame print + components + `wear_per_unit` + packing + own time |
| Cost to cover, profit | as above |
| Price | (cost to cover + profit) / (1 / (1 + s) - c x (1 + g)), rounded **up** to the price ending, with s = `store_gst_pct` / 100 (default 0, until a GSTIN is registered). The store price **includes** GST, and the payment fee (c, the store channel's commission) is charged on the whole amount paid |
| Store GST | price - price / (1 + s) |
| Rounding | price - (full unit cost + shipping + profit + commission + GST on commission + store GST) |

With s = 0 this is the suggested-price formula. If `1 / (1 + s)` is not more than `c x (1 + g)` the answer is `409 fees_too_high`; no tariff in force gives `409 no_tariff`. A quote carries no batch waste.

Worked example (it is a test, `test_price_from_estimate`):
- Inputs: 50 g of PLA at 900 per kg and 120 minutes on a 100 W printer at 8 per kWh. The printer wears 6.00 per hour, and the store channel takes 2 %.
- Settings: wear 1, packing 10, shipping 50, profit 30 %, minimum profit 0 (off), GST on fees 18 %, price ending 9.
- Costs: filament 45.00, electricity 1.60 and printer wear 12.00, so the full unit cost is 69.60. The cost to cover is 119.60 and the profit 35.88.
- Price: (119.60 + 35.88) / (1 − 0.0236) = 159.24, rounded up to **169**. The commission is 3.38, GST on it 0.61 and the rounding 9.53.
- With `store_gst_pct` 18: (119.60 + 35.88) / (1/1.18 − 0.0236) = 188.72, rounded up to **189**, of which store GST is 28.83.
- With the default minimum profit of 100: 35.88 is less, so the profit is 100.00 and the price (119.60 + 100) / (1 − 0.0236) = 224.91, rounded up to **229**.

`unit_cost` on the stock lot stores the product cost (without waste, which is reported on its own). The suggested price is computed on screen and when a listing is edited; it is not stored, so the number the owner sets in `channel_listing.price` is always the real one.

Example with made-up numbers: a 2-hour batch on a 100 W average printer at 8 per kWh costs 1.60 in electricity. With 90 g of PLA at 900 per kg (81.00) and 9 good units, the cost per good unit is about 9.18 before packing, wear, shipping, commission and profit. If the printer cost 30,000, has a 6,000 parts budget, can be sold for 6,000 and lasts 5,000 hours, wear is 6.00 per hour: 12.00 for the batch, and the cost per good unit becomes (81.00 + 1.60 + 12.00) / 9 = 10.51.

Example with parts: a run printing 4 Heads of 20 g and 8 Legs of 5 g costs 60.00. The weights are 80 g and 40 g, so the Head line gets 40.00 (10.00 a piece) and the Leg line 20.00 (2.50 a piece). If one Head is rejected, 10.00 is waste.

## Constraints and indexes

**Unique**

| Table | Columns |
|---|---|
| product | sku |
| print_batch | batch_no |
| sales_order | order_no; (channel_id, channel_order_ref); public_token; payment_ref when not blank |
| channel_listing | (product_id, channel_id) |
| shipment | awb |
| lithophane_unit | unit_code |
| lithophane_size | lower(name) |
| component | lower(name) |
| lithophane_quote | token |
| sync_event | (source, external_id) |
| product_part | (product_id, lower(name)) |
| part_alias | (product_id, lower(alias)) |
| printer_assignment | printer_id |
| print_run_spool_usage | (run_id, spool_id) |
| electricity_tariff | effective_from |

**Check constraints**

- `stock_lot`: `on_hand >= 0` and `reserved >= 0` and `reserved <= on_hand`.
- `print_batch`: `qty_good >= 0`, `qty_rejected >= 0`; `ended_at >= started_at` when both are set.
- `filament_spool`: `grams_left >= 0`.
- `product_part`: `qty_per_product > 0`, `weight_g >= 0`.
- `print_run`: `ended_at >= started_at` when both are set.
- `print_run_line`: every quantity `>= 0`; `qty_skipped <= qty_printed`; `qty_good + qty_rejected <= qty_printed - qty_skipped`; an implicit line has no part.
- `part_stock_lot`: `on_hand >= 0`.
- `tariff_slot`: `rate_per_kwh >= 0`; the 24-hour cover is checked in code.
- `printer`: `life_hours > 0`; `purchase_cost`, `parts_budget`, `resale_value` each `>= 0`; `resale_value <= purchase_cost + parts_budget`.
- Every status column has a check listing its allowed values.
- `lithophane_unit`: status `printing` or later requires `approved_at` to be set.

**Indexes** (beyond primary and foreign keys)

| Table | Index | Used for |
|---|---|---|
| stock_lot | product_id | Available stock per product |
| stock_movement | (lot_id, occurred_at) | Ledger per lot, nightly recompute |
| sales_order | (status, placed_at) | Order queues on the admin screens |
| sales_order | customer_id | Customer history |
| print_batch | (status, printer_id) | What is printing now (older batches) |
| print_run | (status, printer_id) | What is printing now; runs waiting for review |
| print_run | printer_id, unique where status is `printing` | One running print per printer |
| print_run | (batch_id, started_at) | A batch's runs |
| shipment | status, partial: not delivered | Tracking refresh job |
| audit_log | (table_name, row_id) | History of one record |
| lithophane_quote | (status, expires_at) | Purging expired, unpaid quotes |

**Rules enforced in code, not only in the database**

- Stock changes, for products and parts alike, go through one service function that writes the movement and updates the lot in one transaction, with the lot row locked.
- Only users with the Owner role can post an `adjust` movement or change a setting.
- Photos and generated files are never stored in the database, only S3 keys.

## Open questions

- **Mixed plates.** Decided in P1.8: a batch is one product, printed in many runs, and a run's lines are that product's parts. A plate holding parts of another product is not covered: its names do not match and the run needs review.
- **Bundles and variants.** Colour or size variants are not modelled yet (multi-piece products are, as parts). Simplest start: each variant is its own product with its own SKU.
- **Returns and RTO.** A returned unit comes back as `return_in` only after a check; whether damaged returns become scrap or rework is not decided.
- **GST detail.** Invoice numbering, HSN codes and the tax split (CGST, SGST, IGST) wait for the GSTIN decision in the plan.
- **Customer data on marketplaces.** Amazon and Flipkart limit what buyer data may be stored and for how long; check their rules before building the import.
- **Wear and own time.** Whether these are fixed amounts per unit in settings or calculated from print hours is not decided; fixed amounts are the starting point.
- **Multiple locations.** One shelf location per lot is enough for now.

## Store customer accounts (#337)

**store_account**: a store customer who signs in. Never a staff user: no role, no panel login.

| Column | Type | Notes |
|---|---|---|
| email | text, unique | Lower-case; verified by the first code sign-in, which makes the account |
| password | text | A Django password hash; blank = none set (signs in by code) |
| name, phone | text | Optional profile |
| verified_at, last_login_at | timestamptz | |
| active | boolean | An inactive account cannot sign in |

**store_address**: an account's address book: name, phone, line1, line2, city, state, pincode, is_default (at most one per account, `store_address_one_default`). At most 10. A ship-to used at checkout is saved here when new.

**store_login_code**: a 6-digit sign-in code: email, `code_hash` (HMAC-SHA256 with the secret key; the code itself is never stored), expires_at (10 minutes), tries (5, then dead), used_at. Asking for a new code ends the email's older ones; at most 5 an hour and 20 a day per email; codes older than two days are deleted.

**store_session**: a signed-in browser: account, `key_hash` (SHA-256 of the cookie's key), method (`code` or `password`), expires_at (30 days). Changing the password ends the account's other sessions; signing out deletes the row.

**store_cart_line** (#339): a line in an account's cart. Either `product_id` (a listed stocked product) × `qty` (1 to 20), or `quote_token` (a priced lithophane or honeycomb quote, a ready-made design's too; qty 1), never both (`store_cart_line_one_kind`); one line per product and per quote; `seen_price` is the unit price when added (a read flags a change once, then remembers it). At most 30 lines. Emptied by the checkout.

**store_wishlist_item** (#339): something an account saved for later: `product_id` (a shop product or a lithophane design) or `honeycomb_design_id`, exactly one (`store_wishlist_one_kind`), each once.

