# Honeycomb wall art

A portrait turned into a black honeycomb lattice that hangs on a white wall. It moved here from its own Django app (`honeycomb_app`, app `studio`) into `backend/apps/honeycomb/` in phase 2 (milestone P2.10). This page carries over that app's engine, frame-size and printing guides and grows with each P2.10 issue.

**Where things run.** `make_spec`, `spec_problem` and `clean_settings` need only numpy and PIL, so the API uses them directly. Cutting the person out (rembg with the `u2net_human_seg` model, about 1 GB of RAM) and building the STL parts (shapely, manifold3d, trimesh) run on the honeycomb worker. That is the `honeycomb` target of `backend/Dockerfile` (#253), with the model baked in at `U2NET_HOME=/opt/u2net` so it is never downloaded at run time, run as the `honeycomb` service in `docker-compose.yml` (`celery -A mstmakes worker -Q honeycomb --concurrency 1`). The default worker does not take the `honeycomb` queue, so without this service quotes stay `preparing`. Their libraries are in `backend/requirements-honeycomb.txt`, which CI installs so the engine tests run. Tests never call rembg: they hand `prepare` a ready cut-out.

**Price.** Unlike the old app there is no fixed price per size: an instant estimate from the cells, then the exact price from slicing the real parts with the honeycomb print profile (P2.10 "Instant estimate" and "Exact price").

## What is on sale (#385)

Only line art has passed its print tests, so it is the only product sold from a customer's photo. All black, black & white and the lithophane are **researching**: the store refuses a new photo piece (409 `not_on_sale`), while staff can still test-slice their frames, tune designs and finish orders already placed. The Owner switches each one in Settings → Store products. Ready-made designs stay on sale in every style.

## Customer flow (store)

1. `GET /store/honeycomb/options/?style=`: one product's frames on offer and the engine numbers (#327). The store's `/photo/honeycomb` lists the three products; each opens its own studio (#328).
2. `POST /store/honeycomb/quotes/` (consent, Turnstile), then PUT the photo to the link and `POST .../submit/`.
3. The honeycomb worker cuts the person out (`prepare_photo`, rembg). The store polls `GET .../quotes/{token}/` until `ready`, then downloads the prepared image and draws the live preview.
4. While the customer adjusts the picture, the store asks for the instant estimate (#246).
5. "Get final price" (`POST .../price/`): the honeycomb worker builds every part, and the slicer worker slices each part on its own plate with the frame's print profiles (the joiner counts twice). The final price comes from those minutes and grams (#247). If it is more than 10 % above the estimate, the customer accepts it. Changing the settings needs a new final price.
6. Order (#249): the shop's checkout takes the honeycomb quote's token (`H<id>` order). Once paid, a honeycomb unit is made with copies of the photos and the print files: ready to print.
7. Staff (#250): `/honeycomb/units/` lists the units with links to every file. Production moves a unit `built` → `printing` → `done`, and the order goes `ready` once all its pieces are done. **Rebuild** makes the parts again from the unit's own prepared image (for example after an engine fix; an imported order can be rebuilt once it has a prepared image, #252); its old sliced files are dropped.

**Admin panel (#251).** **Frame sizes** (`/frame-sizes`, Owner and Production Manager; Packing reads) lists each frame with a to-scale drawing per orientation, its printed size and the panel cut, and the reason when the A1 cannot print it. Add and edit cover every field, including the print profiles, and the **Test slice** prices the reference portrait in a saved frame. **Honeycomb** (`/honeycomb`) lists the pieces with the customer's preview as a thumbnail and status tabs. A piece's page shows the photo, the customer preview and the print preview side by side, the settings, the parts (size, grams, closed), the keyholes, downloads (fresh links on click), **Rebuild STL** and the status buttons.

**Store page and parity (#248).** `store/src/pages/Honeycomb/` is the page. Since #283 it has the old app's studio layout (`honeycomb.css`, scoped under `.hc`), and since #289 the shared premium store style (`branding/premium.css`, the brand fonts): the white-wall preview on the left, three numbered cards on the right (1 Upload a photo, 2 Make it yours, 3 Price and order, with the shop checkout restyled like the old order form), and the three "how it is made" points below. The store's own header and footer stay. `web-shared/honeycomb/cells.ts` is the TypeScript copy of `make_cells`, `cell_stats` and the canvas drawing, shared by the store and the admin panel (#367; `prepared.ts` turns a decoded PNG into its input, each app decoding with fast-png; the folder imports no npm package and is linted by the store's `npm run lint`). `backend/apps/honeycomb/tests/fixtures/cells.json` holds 8 cases (detail 1 and 5, landscape with zoom and pan, hexagon, circle, two panels, extreme tone) built from the committed reference portrait:
- a backend test checks the engine still gives that file;
- the store's `cells.parity.test.ts` checks the browser gives the same cells and stats.

After a deliberate change to the cell rules, run `python manage.py export_honeycomb_fixtures` and port the change to `cells.ts`. Both tests fail until the two agree.

**The prepared photo in the browser.** The page downloads the PNG with `fetch` and decodes it with `fast-png` (`honeycomb/loadPrepared.ts`), never through a canvas. A canvas premultiplies alpha, so the tone of every background pixel would read as black, while the engine keeps it, and the edge cells sample it. The parity test uses the same decoder. Downloading from the bucket needs its CORS rule to allow `GET` from the store's origins (`backend/README.md`).

**On the page:**
- The controls lock while a final price is worked out. A price that comes back for a piece already changed is dropped.
- The price poll rides out a few failed checks, and "Try again" follows a price still being worked out instead of asking again.
- A prepared photo that fails to load can be retried on the same quote.
- Two sliders move the face, as dragging does, for keyboard users.

Quotes never ordered lose their files and are set `expired` after `HONEYCOMB_QUOTE_KEEP_HOURS` (48). The row stays for the record. docs/05 "honeycomb_quote" has the details.

A unit's photo and every file made from it are deleted by the lithophane photo rule: once the order's return window after delivery has passed, or at once for a cancelled order (`purge_honeycomb_photos`, nightly 04:25 IST). docs/05 "honeycomb_unit" has the details.

## Ready-made designs (#298)

**Per product (#329):** a design has the style of one product (`settings.style`: `honeycomb`, `duo` with its `dark`, or `line` with its line settings) and is priced and sold only at that product's frames. The admin's design page offers all three styles; the store lists a product's designs with `?style=`, and each product's studio links to them.

The shop's own artworks, sold in any frame with no upload. In the admin panel (Store → Ready-made designs → Honeycomb) the Owner or Production Manager:

1. creates a design (name, description, portrait or landscape);
2. uploads the artwork. It is prepared on the honeycomb worker like a customer photo, then priced at every active frame that offers its orientation. Each frame is a staff pricing quote through the same build and slice chain, so a design's price is a customer piece's price;
3. checks the prices per frame (and the parts zip), sets an own price where wanted, and puts it on sale, optionally on the store home page.

**In stock (#361):** on a design's page, the panel's Frames and prices table has **Make stock product** per priced frame: a batch-tracked product of the design in that frame, printed ahead through a normal batch (Plan a batch, print, QC, close). While it has stock the store sells that frame from stock (cart, reserved at checkout, packed from stock); otherwise the frame is printed to order as below, and the store says it ships within `design_print_days`. An all-black design keeps its desk stand offer in both cases. New art, orientation or settings unlink the stock products (their stock stays). The customer picks the design and a frame and orders. The quote is priced and accepted at once, and from checkout on it is a normal honeycomb piece (unit, print files, retention). New art, a new orientation or new settings take a design off sale until it is priced again; after a frame, profile or pricing change, use Re-price. Details: docs/05 "honeycomb_design", docs/06 "/honeycomb/designs/".

## Import from the old app (#252)

`python manage.py import_honeycomb <old DATA_DIR> [--dry-run]` brings the old app's frames, orders and files over once (`apps/honeycomb/importer.py`).

**How to run it:**
1. Stop the old app.
2. Copy its data volume (the folder with `db.sqlite3` and `private/`) to the server. Point the command at the copy, never at the live folder. The command only reads it (sqlite opened read-only), but a copy keeps the live app safe.
3. Run it with `--dry-run` first. It prints what it would do and writes nothing.
4. Run it for real. Read the summary, then correct the prices it lists on the orders.
5. Running it again is safe: orders already imported (by their old number) are skipped.

**What it does:**
- **Frames:** an old frame matches one here with the same name (any case), shape, picture size and frame width. Otherwise it is created **inactive** ("<name> (old)" when the name is taken; a later run matches that name too), so it never reaches the store before a test slice. A frame the A1 cannot print is not created and is listed; its orders still come in, with the frame as it was saved on each order. Old fixed prices are not carried to frames.
- **Orders:** one per old order, oldest first, on the **WhatsApp** channel. `channel_order_ref` is the old `HC-…` number and the order date is kept. Times are read as UTC (the old app ran with `USE_TZ`). A customer is reused only when name, phone, email and address all match, so an order never takes another order's address. The old client and staff notes have no field here: they are kept in the order's audit entry and listed in the summary. The one item is the frame's product at the old frame price (GST-inclusive; split with `store_gst_pct`), or 0 when the frame had no price. Every order's price is listed to check. Status:

  | Old | Order / payment | Unit |
  |---|---|---|
  | new | new / pending | `built` with a zip, else `awaiting_build` |
  | confirmed | in_production / pending | same |
  | paid | in_production / paid | same |
  | printing | in_production / paid | printing |
  | shipped | shipped / paid | done |
  | done | delivered / paid | done |
  | cancelled | cancelled / pending | cancelled |

  A confirmed order with its unit is `in_production`, as a native order would be. Paid imports record `payment_method` `other`, `payment_id` `import:<old number>`, and `paid_at` set to the order time (the old app kept no payment time). Paying or confirming an imported `new` order later makes no second unit: `create_units` only makes the units an item is still missing. Each change is audited (`via: import_honeycomb`).
- **Units:** a new `HC-0001`-style code with `legacy_number` set, the frame spec, settings and build stats. The files (original photo, prepared image, client preview, final preview, STL zip) are copied under `honeycomb/<unit_code>/`. A missing file is left blank and listed. A path outside `private/` is never read. **Cancelled orders' photos are not copied** (`photo_deleted_at` is set): the retention rule would delete them at once.
- Each order has its own transaction. One that fails is listed with its reason, its copied files are removed, and the others still come in. The command then ends with an error so it is noticed.

**Retention:** an imported order that was already shipped or delivered has no shipment here. Its photos are deleted once the return window has passed after the import (docs/05 "honeycomb_unit").

## Engine

All logic is in `backend/apps/honeycomb/engine.py` (copied from the old app's `studio/engine.py`). The live-preview half is mirrored in the browser (the old `honeycomb.js`; the store's TypeScript port comes with the store page).

### Units and coordinates

- Everything is in **millimetres**.
- In 2D, the origin is the **top-left corner of the art area** (inside the frame) and **y points down**, like an image.
- The frame sits outside the art area, so its coordinates can be negative. `spec["origin"]` is the outer top-left corner.
- In 3D, y is flipped (y up) and z = 0 is the **front face**, which prints on the bed.

### Constants

| Constant | Value | Meaning |
|---|---|---|
| `LATTICE_T` | 2.5 mm | Honeycomb thickness |
| `FRAME_T` | 6.0 mm | Frame depth; the extra 3.5 mm keeps the lattice off the wall and casts a shadow |
| `MIN_WALL` | 0.4 mm per cell side | Neighbouring cells share a wall, so the thinnest printed wall is 0.8 mm (two 0.4 mm lines) |
| `BG_WALL` | 0.45 mm per side | Background grid walls, 0.9 mm printed |
| `GAMMA` | 0.75 | Brightens mid-tones so faces open up |
| `DARK_EXP` | 1.5 | Keeps mid-tones light; only real shadows get thick walls |
| `DETAIL_CELL` | 1: 4.5, 2: 4.0, 3: 3.5, 4: 3.0, 5: 2.75 mm | Detail slider → face cell size across flats |
| Background cells | 3 × face cell size | e.g. 9 mm at detail 4 |
| `BED` | 254 mm | Longest side of one printed part (A1 bed 256 mm, 1 mm margin each side) |
| `MAX_LONG` | 508 mm | Longest frame allowed (two panels) |

Client settings and their limits (`DEFAULTS`, `LIMITS`, `clean_settings`):

| Setting | Default | Range | Effect |
|---|---|---|---|
| `detail` | 4 | 1–5 | Face cell size (see table above) |
| `brightness` | 0.12 | −0.4 to 0.4 | Added to tone before the curve |
| `contrast` | 1.5 | 0.8–2.2 | Spread around mid-grey |
| `zoom` | 1.0 | 1.0–2.5 | Photo scale inside the art area (1 = just covers it) |
| `panx`, `pany` | 0, −0.2 | −1 to 1 | Which part of the photo shows when zoomed or cropped |
| `orient` | portrait | portrait / landscape | Swaps art width and height |
| `frame` | (first active) | FrameSize id | Checked against the active sizes by the quote service (P2.10 "Quotes") |

Unknown keys are dropped and out-of-range numbers are clamped, so a tampered request can't break a build.

### Step A: `prepare(photo)` → prepared image

1. Fix the EXIF rotation, convert to RGB, and shrink so the longest side is at most 1600 px.
2. **Cut-out:** rembg with `u2net_human_seg` gives a person mask (alpha > 127 = subject). If less than 2% of the photo is a person, the whole photo is treated as the subject.
3. **Grey and sharpen:** grey = 1.8 × photo − 0.8 × Gaussian blur, with σ = max(1, width / 650). This makes glasses, eyebrows and smiles crisper.
4. **CLAHE** (local contrast, clip 2.0, 8 × 8 tiles) brings out detail in both bright and shadowed areas.
5. **Normalise on the subject only:** map the subject's 2nd–98th percentile grey to 0–1, so every skin tone and exposure uses the full range.
6. Save as an `LA` PNG: L = tone (0–255), A = subject mask (0 or 255).

### Step B: `make_cells(prepared, settings, spec)` → cells

**Photo placement (`Sampler`).** The photo is scaled to cover the art area (`k = max(art_w / img_w, art_h / img_h) × zoom`, in mm per pixel), centred, then shifted by `panx` / `pany` across whatever overflows. A point outside the photo counts as white and not subject.

**Two passes over the art's bounding box,** first the background grid (cell size 3d), then the subject grid (cell size d). Cells are pointy-top hexagons with circumradius `r0 = d / √3`, rows `1.5 · r0` apart, and odd rows shifted by `d / 2`. Each cell centre is checked against the subject mask, so each grid only fills its own region.

**Subject cell wall:**

```
l    = average tone of 9 points (3 × 3, spaced r0/2) around the centre
l    = clamp((l − 0.5) × contrast + 0.5 + brightness, 0, 1) ^ GAMMA
dark = (1 − l) ^ DARK_EXP
a    = d / 2                      (apothem)
lw   = max(dark × a × 1.05, MIN_WALL)
solid cell if lw ≥ 0.92 × a, otherwise a ring with inner circumradius r0 − lw / cos30°
```

**Background cells** always get `lw = BG_WALL`, so the background grid is always visible.

The thickest walls go where the face is darkest, so the open (wall-coloured) area matches brightness. Because every cell keeps at least `MIN_WALL`, the lattice always holds together.

### Frame shapes: `make_spec(shape, art_w, art_h, frame, orient)`

| Shape | Art outline | Outer outline |
|---|---|---|
| `rect` | Rectangle | Rectangle grown by the frame width |
| `hexagon` | Inscribed in the art box: **pointy-top** when tall, **flat-top** when wide | Grown by the frame width with sharp corners (`_offset_convex`) |
| `circle` | Ellipse inscribed in the art box (a circle when width = height), 144 points | Ellipse with both radii plus the frame width |

Art width and height are entered as portrait; landscape swaps them. The spec contains `art`, `art_poly`, `outer_poly`, `origin`, `outer` (printed size), `panels` (1 if the longest side ≤ 254 mm, else 2) and `split` (`v` = left/right when wider than tall, `h` = top/bottom). `spec_problem()` refuses specs whose shorter side is over 254 mm or longer side over 508 mm.

### 2D geometry: `lattice_geometry(cells, spec)`

1. Each cell becomes a hexagon (outer radius + 0.01 mm so neighbours fuse) with a hexagonal hole, or a solid hexagon.
2. Union all cells and clip to the art outline.
3. Add the frame ring (outer outline minus art outline).
4. **Opening:** shrink 0.225 mm, then grow 0.225 mm (sharp corners). This removes slivers under about 0.45 mm wide, which the printer can't make and which would otherwise create broken meshes.
5. Keep the largest connected piece. The count of any other piece over 0.5 mm² is reported as `loose_bits_removed` (it should be 0).

### Keyholes: `find_keyholes(spec, frame)`

Each keyhole has a 6 mm head hole and a 3.0 mm slot running up from it. In depth, measured from the front face:

| z range | Part |
|---|---|
| 0–2.0 mm | solid front skin |
| 2.0–4.5 mm | wide cavity (head hole plus a 6 mm wide slot) that holds the screw head |
| 4.5–6.1 mm | back lip: head hole plus a 3.2 mm slot for the screw shank |

Placement works for any shape. It starts 42% of the art width either side of centre and steps inward 1 mm at a time until **both** keyholes fit entirely inside the frame band (with 1 mm to spare) in the upper half of the piece. If no pair fits, it tries one keyhole in the centre. If even that won't fit, there are none, and the README says to use Command strips. The spacing is reported in the build stats and README.

### STL parts and package: `build_parts` / `package` / `build_package`

1. Make the cells and geometry, render the preview PNG, and place the keyholes (every style; the desk stand is a product of its own, see "Desk stand").
2. Extrude: geometry 0 → 2.5 mm, frame ring 2.5 → 6.0 mm. Union and subtract the keyholes with manifold3d. The result is always closed (watertight).
3. **Panels:** for one-panel sizes, a single STL (two, `_black` and `_white`, for line art and black & white). For two panels, cut the geometry at the art centre (left/right or top/bottom), add the keyholes to the panel(s) holding the top of the frame, move the second panel near the origin, and add `joiner_x2.stl` (9 × 60 × 2 mm, print two).
4. `build_parts` returns the STL bytes per part, the preview and the stats: the slicer slices each part on its own plate. `package` zips the STL(s), `preview.png` and `README.txt` with print settings, hanging instructions and per-part grams and size. `build_package` is both together (the staff download).

`stats` (to be saved on the honeycomb unit as `build_stats`, P2.10 "Checkout and units") has the style, cell count, `loose_bits_removed`, outer size, shape, orientation, keyhole count and spacing (units built before #336 may still have `stand_mm`, the desk stand's length and depth), and for each part whether it's watertight, its volume, grams of PLA (at 1.24 g/cm³) and bounding box.

### Tuning guide

| You want… | Change | Notes |
|---|---|---|
| Finer faces | Lower `DETAIL_CELL` values | Below about 2.75 mm with 0.8 mm walls, faces turn grey and muddy; consider a 0.2 mm nozzle profile |
| Lighter overall look | Raise `GAMMA` toward 0.85, or the default brightness | The constants will reach the browser through the store API; any rule change must be mirrored in the browser port |
| Thinner walls (0.2 mm nozzle) | `MIN_WALL` 0.2, `BG_WALL` 0.25 and smaller `DETAIL_CELL` | Also lower the opening radius (0.225) to match |
| Stiffer piece | `LATTICE_T` 3.0 | Adds weight and print time |
| Bigger gap from the wall | `FRAME_T` 7–8 | Update the keyhole depths if you change it a lot |

Constants passed to the browser: `detail_cell`, `defaults`, `limits`, `min_wall`, `bg_wall`, `gamma`, `dark_exp` (to be served by the store's honeycomb options endpoint, P2.10 "Quotes"). Any new rule must be coded in both `engine.py` and the browser port, and the parity test (P2.10 "Store page") keeps them together.

## Line art (two colours; #308)

A second style, `style = "line"`, from the honeycomb app (commit `4136eff`): a black ink-style drawing and frame over an even **white** honeycomb mesh. It prints in black and white PLA on the AMS as **one object with two parts**.

- **Preparing:** `prepare` returns an RGBA image: R the tone (as before), **G the ink**, A the subject mask. `ink_map` draws the ink like a pen drawing on white paper. **Lines:** a flow-based difference of Gaussians (Kang, Lee and Chui, *Coherent line drawing*, 2007): the picture's flow (edge directions, from the smoothed structure tensor, `PEN_FLOW`) is found first; a difference of Gaussians across each edge (`PEN_LINE`) is then averaged along the edge's own curve (`PEN_RUN`), so lines come out long, smooth and unbroken instead of scribbled. They are scaled to the strongest lines on the person and lifted (`PEN_LIFT` 0.45) so faint features (nose, lips) still draw; very dark areas count too; and the silhouette gets an outline. **Small photos:** a photo narrower than `INK_MIN_W` (1100 px) is drawn that wide and scaled back, so the line scales never fall under a pixel and a small upload draws as finely as a big one. **Hair:** with the colour photo, the face is found by skin colour: the topmost skin blob shaped like a face (it fills at least half its box, is 0.8 to 2.2 times as tall as wide, 15 to 80 % of the person's width, near the middle, and ends in the upper 70 % of the person). A skin-coloured shirt or bare arms joined to the face, or a raised hand, fail these checks, and then no strands are drawn at all (a wrong face once covered the face and arms with strands). The face is an oval in the blob's lower middle; the rest of the head above the chin is hair. The hair is then drawn as strands along its own, smoother flow (`HAIR_FLOW`): evenly spaced streamlines (after Jobard and Lefer) at least about `HAIR_SEP` apart (about 2.8 mm on a Medium frame, so the printed strokes stay apart), more of them where the hair is dark, each turning gently, so the hair reads as flowing pen strokes instead of a black mass (dark hair counts only `HAIR_DARK` 0.3 on its own). The strands are placed by a fixed seed: the same photo always draws the same. A grey photo, or one with no face found, gets the lines only. Photos prepared before this change keep their ink until uploaded again. Prepared images from before line art (LA) get their ink on the fly (`upgrade_prepared`) when they are built in this style.
- **Strokes:** `line_mask` samples the ink on a 0.25 mm grid (`LINE_STEP`) with the same zoom and pan as the cells. A square is ink when it reaches `line_threshold` (more `lines`, lower threshold). Specks under 1 mm² go, and every stroke grows by `LINE_GROW 0.4 + weight` mm, so it is at least 0.8 mm wide. **Smooth outline:** the grid is not printed square by square. `stroke_field` blurs it with a binomial kernel (`SMOOTH_KERNEL` 1-4-6-4-1, `SMOOTH_PAD` 3 empty squares round it); its 0.5 level, read between square centres, is the strokes' outline. `smooth_mask_geometry` traces it at `LINE_STEP / SMOOTH_UP` (0.0625 mm), averages each traced point with `SMOOTH_RUN` 2 neighbours on each side and drops the points a straight line covers, so curves print as curves, not 0.25 mm steps. The estimate still counts grid squares (`black_mm2`); the outline's area is within a few per cent of it.
- **Mesh:** `mesh_cells` lays an even honeycomb of `mesh` mm (across flats) with 0.9 mm walls over the art box. A stroke left floating inside a big mesh hole (an open mesh) is tied to the nearest wall with a 1 mm white bridge (`BRIDGE_W`, up to `BRIDGE_MAX` 12 mm away), so it is not lost (`loose_bits_removed` stays 0).
- **Parts** (`line_geometry`, `_line_bodies`); the front face is on the bed:

  | Part | Contents | Thickness (mm) |
  |---|---|---|
  | **Black** | strokes and frame | front 0–1.6 (`LINE_T`) |
  | **Black** | the frame ring, with the keyholes | 1.6–6 |
  | **White** | the mesh around the strokes | 0–1.6 |
  | **White** | mesh plus a backing under every stroke, which holds the drawing together | 1.6–2.5 (`LATTICE_T`) |

  Files: `<label>_black.stl` and `<label>_white.stl`, per panel for two panels (`..._panel_top_black.stl` and so on), plus the black joiner.
- **Settings:** `lines` 0.7 (0–1), `weight` 0.05 (0–0.6 mm), `mesh` 4.5 (3.5–11 mm; a bigger mesh uses less white filament). `zoom` and `pan` are shared; `detail`, `brightness` and `contrast` do nothing in this style.
- **Estimate inputs:** `line_stats(mask, cells, spec)`: `black_mm2` (the stroke squares inside the art, on the same grid the browser uses), `mesh_mm2` (the mesh walls of the cells inside the art, the `cell_stats` rule), `art_mm2` and `frame_mm2`.
- **Price (#309):** the instant estimate takes the strokes' area from the browser; the mesh is the server's own (from `mesh`). The printed area is the mesh plus the strokes less their overlap, through `LATTICE_T`, so the honeycomb's fitted formula applies. The **AMS allowance** is added per plate (each panel of a two-panel piece is a plate): `honeycomb_ams_minutes` and `honeycomb_ams_purge_g` in Settings. While no white filament can be found (no frame profile and no default), the store gets no line-art price (`line_from_price` null). Note: each part is sliced on its own plate, so a panel's start sequence may be counted twice; compare with the first real prints and adjust the allowance if needed. The exact price slices the white parts with the frame's **white filament** (Frame sizes, or the default "Matte white PLA" under Print profiles) and the rest with the black, then adds the same allowance. Ready-made designs in line art are estimated from the reference stroke share; their price is the sliced one.
- **In the store (#310; since #328 line art is its own product page, `/photo/honeycomb/line`, with no style picker):** the page Line art shows its own sliders (Lines, Line weight, Mesh; zoom and pan are shared) and draws the white mesh, the black strokes and the frame live (`web-shared/honeycomb/cells.ts`: `meshCells`, `lineMask`, `lineStats`, `buildArt`, `draw`). The estimate sends the strokes' area. A photo prepared before line art asks to be uploaded again. The preview paints the strokes at the canvas's own resolution from the same field (`strokeField`, `fieldAt`), with a one-pixel soft edge, so it shows the curves the print will have. `fixtures/lines.json`, written from `reference/prepared_rgba.png` by `export_honeycomb_fixtures`, keeps the browser's strokes identical to the engine's (row and column counts, `black_mm2`, the mesh stats, `smooth_px`: the fine pixels inside the smooth outline, which `smoothCount` must match). The panel's 3D preview still builds the strokes from grid squares.
- **Ready-made designs (#311, #329; tuned in the panel since #368):** a design's **Tune** panel (the Details form keeps name, description and orientation) has **Product**: Honeycomb (all black), Black & white or Line art, a frame to see it in, and the studio's own sliders (Detail, Brightness, Contrast, then Dark areas, or Lines, Line weight and Mesh; Zoom, Sideways, Up or down; drag the 2D preview to pan), with a live **2D** preview (the shared engine, `web-shared/honeycomb/`) or **3D** one (three.js: the frame, the lattice, line art's strokes in front of its white mesh, black & white's coloured front; keyholes and the frame's lip left out). Its frames and engine numbers are the store's options. **Save settings** (after a confirm while on sale, with own prices or with stock products) prices the design again at that product's frames (off sale, own prices cleared, stock products unlinked); the store names the product on its card ("All black · with an optional desk stand", "Black & white · two colours", "Line art · two colours"), its page and the Home Trending chip.
- **Printing:** import both STLs of a piece together and answer Yes to "Load as a single object with multiple parts". Black part: black PLA; white part: white PLA. Colour changes happen only in the first ~13 layers; keep the prime tower on. The README in the zip says the same.

## Black & white (two colours; #326)

`style = "duo"`, wall-mounted. The first real all-black print hung on a wall showed a dark, unclear subject, so this style keeps the honeycomb white and turns it black only where the face needs it. Ported from the old app (`honeycomb_app` `f3569a9`).

- **Cells:** `make_cells` with even walls: `DUO_WALL` 0.5 mm per side in the subject and `DUO_BG_WALL` 0.5 mm in the background (1.0 mm shared). A cell turns solid only below `DUO_SOLID_T` (0.08) tone, in the deepest shadows. The tone is carried by colour, not by wall width.
- **Colour map:** `colour_map(prepared, settings, spec)` works at `COLOUR_PPM` 6 px/mm over the art box. A pixel is black when it is on the person **and** either darker than the `dark` setting (0.36, range 0.15 to 0.6, "Dark areas") or on an edge (ink ≥ `DUO_INK` 150: the outline, eyes, glasses, mouth). The background is never black. It needs the ink channel, so an old LA image is upgraded with `upgrade_prepared`, as for line art.
- **Bodies:** `duo_geometry` builds the lattice and frame as one connected part, plus the white **cap**: the lattice inside the art minus the black areas, opened by 0.15 mm so no white sliver is under 0.3 mm. `_duo_bodies` makes `_black` (lattice and frame, minus the cap) and `_white` (the cap, the front `CAP_T` 0.8 mm only, 4 layers). Colour changes happen in the first 4 layers only.
- **Parts:** `<label>_black.stl` and `<label>_white.stl` per panel, printed as one object on the AMS, with keyholes like line art. The preview `render_duo_preview` shows white walls, black where the map is black, and holes that show the wall (darker in the subject, where the wall behind is in shade).
- **Price (#327):** the estimate takes the cell stats like the honeycomb (the fitted formula holds: the cap swaps colour, not volume), with the duo floor, plus the AMS allowance per panel (`honeycomb_ams_minutes`, `honeycomb_ams_purge_g`). The exact price slices `_black` on the frame's black filament and `_white` on its white one.
- **Store:** Black & white frames are its own product's (#327); its studio is `/photo/honeycomb/duo` (#328). The browser draws it like the print: `makeCells` with the duo walls and `colourMap` (engine.colour_map, worked in float32 steps as numpy does, so the parity fixture `duo.json` matches pixel for pixel), painted per pixel over the art from that same colour map, read at its pixels per mm as the server's preview reads it (white walls, black where the map is black, holes showing the wall). The map is worked out once per picture; a drag only repaints.
- **Old photos:** a photo prepared before line art is an LA image without ink. `python manage.py upgrade_honeycomb_prepared` (on the honeycomb worker, which has OpenCV; `--dry-run` counts) rewrites the ones of quotes still being designed (ready or priced; a quote being priced is left alone) as RGBA with ink, counting missing and unreadable files. Ready-made designs need nothing: the server adds the ink whenever it builds one. Until then the black & white and line-art pages ask for the photo again.

## Three products (#327)

The honeycomb is sold as three products, each on its own store page with its own frames (`frame_size.style`): **Honeycomb** (all-black; a desk stand can be added, #336), **Black & white** (`duo`) and **Line art** (`line`). The panel's Frame sizes page shows a Product column and filter, and **Copy** makes a frame for another product with the same values and bill of materials. A frame is offered only when the store can price it (`offer_problem`): a two-colour one needs a white filament. Ready-made designs are offered at the frames of their own style.

## Desk stand (a product of its own; #326, #336)

A printed desk stand holds a piece upright on a desk, where light from behind brings the face out. Since #336 it is a **stocked product of its own**, not part of the piece: every piece (all three styles) keeps its keyholes and its parts file has no stand, and the customer may add the stand that fits the frame (#340).

- **Products:** each frame links a stand per orientation it offers (`frame_size.stand_portrait`, `stand_landscape`: batch-tracked accessory products), because the slot follows the frame's bottom edge. In the panel's Frame sizes, **Make the stand products** creates "Desk stand – <frame> <shape>, <orientation>" (`STAND-<frame>-P|L`, size in its specs, black PLA, one per plate) and links it; the honeycomb worker makes its STL from the frame (`build_stand`). A copy of a frame keeps its stands. A stand fits only the geometry it was made for, so changing a frame's shape, art size or frame width unlinks both stands, and no longer offering an orientation unlinks its stand (the products and their stock stay); Make the stand products then makes ones that fit. A linked stand still without an STL (its build failed) shows the button too, which builds it again. The stands are printed in batches, QC'd into stock and priced like any stocked product (#335, #338).
- **Names (#341):** the all-black style is **Honeycomb (all black)** (`frame_size.style` `honeycomb`); the store says "with an optional desk stand".
- **In the store (#340):** the studio (every style) and a design's page show **Goes well with: desk stand** with its price while the frame's stand for that orientation is listed and in stock (`stand_offers`), hidden otherwise. Ticked, the preview draws the stand under the piece and the order goes through the cart: the piece and the stand are two lines and two order items (the stand reserved from stock at checkout). The piece's own preview PNG never includes the stand.
- **Shape:** `make_stand(spec)` is a low tapered plinth (`STAND_H` 16 mm, `STAND_TAPER` 2 mm smaller on every side at the top, 6 mm rounded corners). Its slot follows the frame's own bottom edge (straight for rectangles, a V for pointy hexagons, curved for circles) with `STAND_CLEAR` 0.25 mm each side, sinks `STAND_SINK` 8 mm and leans back `STAND_TILT` 12°. Size: `stand_size(spec)` = length `clamp(outer width × 0.72, 100, 240)`, depth `clamp(outer height × 0.28, 60, 90)`.
- **Print:** flat side down, black PLA, 3 walls, 25 % infill (heavier is steadier).
- **History:** from #326 to #336 the all-black honeycomb was printed with its stand and no keyholes, the stand's grams and minutes typed on the frame. A parts file built then may still hold `_stand.stl`; the exact price skips it. Migration `honeycomb 0017` takes every ready-made design priced at an all-black frame off sale, because its prices still hold the stand: **Price again** on each, then publish it again.

## Print profiles (#243)

Honeycomb pieces are sliced with two seeded print profiles, which are the honeycomb defaults (Print profiles page):
- **Honeycomb 0.20 mm** (process, on "0.20mm Standard @BBL A1"): Arachne walls with thin-wall detection, gyroid infill, avoid crossing walls on, first-layer line width 0.42 mm, elephant foot 0.15 mm, outer and inner wall speed 70 and 120 mm/s, first layer 30 mm/s. The base already has 0.20 mm layers, 2 walls, 3 bottom layers and 15 % infill.
- **Matte black PLA** (filament, on "Bambu PLA Matte @BBL A1"): nozzle 215 °C, bed 60 °C, part cooling 100 % (the preset's own is 60–80 %).

**No brim.** The system preset has no `brim_type` key, which would leave the brim to the slicer's automatic choice. So the flattened base `process_standard_0.20.json` carries `brim_type: no_brim`, as `flatten_profiles.py` notes. Per the guide, add a brim on the Print profiles page only if corners lift.

A test print by the owner (#267) confirms the profiles; tune them on the Print profiles page if needed.

## Instant estimate inputs (#243)

`engine.cell_stats(cells, spec)` gives what the instant estimate needs. It uses only the cells and the frame polygons, so the browser's port gives the same numbers:

These are **estimate inputs, not exact measures**. The fit absorbs the difference: background and face cells overlap at the face's edge, a cell centred inside the art counts whole, the build's sliver clean-up is ignored, and the art outline is left out of the walls. Don't use them to compute a real volume.

| Stat | What it stands for |
|---|---|
| `lattice_mm2` | The lattice: the area of the cells whose centre is inside the art, hexagon minus hole, `3√3/2 · (ro² − ri²)` |
| `frame_mm2` | The frame ring: outer polygon minus art polygon (shoelace) |
| `wall_mm` | How much the nozzle traces: every hole's edge (`6 · ri`) plus the outer outline |

```
grams   = honeycomb_grams_lattice · lattice_mm2 · 2.5 / 1000 + honeycomb_grams_frame · frame_mm2 · 3.5 / 1000
minutes = honeycomb_minutes_a + honeycomb_minutes_b · grams + honeycomb_minutes_c · wall_mm
```

These were fitted on 17 sliced builds: grams within 1.0 % on average (2.8 % at most), minutes within 5.8 % (13.4 % at most). `honeycomb_grams_frame` is a fitted factor for the whole 6 mm frame ring, not a density: `frame_mm2 · 3.5 mm` is only its scale. See `slicer/README.md` "Honeycomb". **The estimate (#246):** `POST /store/honeycomb/estimate/` takes the browser's `lattice_mm2` and `wall_mm` for a frame and orientation. It adds the frame area from the frame's own spec and prices the grams and minutes with `quote_price`, the frame's bill of materials included (printed parts and components, #320), on the same channel, printer and rounding as lithophanes. Stats that cannot come from that frame are refused (`bad_estimate`). Like lithophanes, the price never goes below the frame's floor: the grams and minutes of its cheapest possible lattice, which is the background grid only at the coarsest detail. The store options are cached whole under the frames' versions and the store price fingerprint.

**"From" price:** each frame in the store options carries the estimate for a reference portrait (`apps/honeycomb/reference/prepared.png`, the store's sample photo prepared once with rembg) at the default settings, the lowest over its orientations. It is cached per version of the frame and of the store's price inputs.

## Frame sizes

Sizes are managed through `/honeycomb/frame-sizes/` (docs/06) by the Owner and the Production Manager, and in the admin panel with #251. There is no fixed price: each piece is priced from its photo, plus the frame's bill of materials ("What goes with it": printed parts and bought components such as a wall hook; #318–#320), which goes into every quote. Sizes are never deleted, only made inactive. The views described further down ("list page", "edit page") are the old Django admin's. The panel page will offer the same: the printed size and a drawing of each orientation, from the API's `orientations`.

### Fields

| Field | Meaning | Tips |
|---|---|---|
| Name | Shown to clients on the size button, e.g. "Medium" | The same name can be used for different shapes |
| Shape | Rectangle, Hexagon, or Circle / oval | See shapes below |
| Active | Untick to stop offering the size | It vanishes from the client page at once; past orders are not affected |
| Sort order | Lower numbers show first | The first active size is preselected on the client page |
| What goes with it | The frame's bill of materials: bought components and printed parts, added to every quote (the old add-on price became a line of it, #318–#320) | The print itself is priced from the photo (estimate, then slice) |
| Art width / height (mm) | The picture area inside the frame, **as a portrait** | Landscape swaps them. Allowed 60–480 mm |
| Frame width (mm) | Width of the black border | 9–30 mm; 12 mm is the default and leaves comfortable room for keyholes |
| Allow portrait / Allow landscape | Which orientations clients can pick | At least one is required (ignored for perfect circles) |

The list page shows the **printed size** (outer size including the frame) and a small drawing of each size. You can edit price, active and sort order right in the list and save them all at once.

The edit page shows a **Preview** of every allowed orientation with its printed size. A dashed red line marks where a two-panel size is split.

### Shapes and orientation

| Shape | Portrait (tall) | Landscape (wide) |
|---|---|---|
| Rectangle | Taller than wide | Wider than tall |
| Hexagon | Pointy top and bottom | Flat top and bottom |
| Circle / oval | Tall oval | Wide oval |
| Circle (equal width and height) | One option only; the orientation buttons are hidden | |

**Regular hexagon:** height = width × 1.155 (e.g. 180 × 208). Other ratios give a stretched hexagon, which is allowed.

**Perfect circle:** equal width and height (e.g. 200 × 200).

### Size limits (automatic)

The A1 prints parts up to 256 × 256 mm; the app uses 254 mm to leave a margin.

- **Longest side ≤ 254 mm** → one piece.
- **Longest side 255–508 mm** → **two panels** automatically, split across the middle of the long side, plus two joiner plates.
- **Shorter side over 254 mm, or longer side over 508 mm** → refused when you save, with the reason.

Sizes are checked as entered (portrait). Landscape is the same piece turned sideways, so it has the same limits.

### Default sizes (seeded by a migration)

| Name | Shape | Art (portrait) | Printed size | Pieces |
|---|---|---|---|---|
| Small | Rectangle | 120 × 150 | 144 × 174 | 1 |
| Medium | Rectangle | 180 × 225 | 204 × 249 | 1 |
| Large | Rectangle | 228 × 285 | 252 × 309 | 2 |
| Medium | Hexagon | 180 × 208 | 204 × 236 | 1 |
| Medium | Circle | 200 × 200 | 224 × 224 | 1 |
| Medium oval | Circle / oval | 170 × 210 | 194 × 234 | 1 |

Edit or deactivate them freely. Sizes are never deleted, so past orders keep theirs.

### How many faces fit

Detail is limited by how many cells cross a face. With 3 mm face cells, about 15+ cells across a face looks good.

| Art width | 1 person | 2 people | 3 people | 5 people |
|---|---|---|---|---|
| 120 mm | Good | Soft | Not advised | No |
| 180 mm | Very good | Good | Soft | No |
| 228 mm | Very good | Very good | Good | Soft |

For groups, prefer landscape, the largest size, and a heads-and-shoulders crop. See [Tuning guide](#tuning-guide) for finer-detail options.

### Recipes

- **Stop selling Large for now:** untick Active in the list, then save.
- **Hexagon only in portrait:** open it and untick Allow landscape.
- **Add a Small hexagon:** Add frame size → Hexagon, art 130 × 150, frame 10, Allow both.
- **Bigger circle:** Circle, 230 × 230, frame 12 → printed 254 × 254, still one piece.
- **Change a price:** edit the Price column in the list, then save.

### Keyholes per shape

Keyholes are placed automatically (see [Keyholes](#keyholes-find_keyholesspec-frame)): two keyholes as far apart as the top of the frame allows. Rectangles get the widest spacing. Hexagons and circles get them on the upper slanted or curved part of the frame. Each order's build shows the spacing ("Keyholes: 2, 151.2 mm apart"), and the README in the zip tells you how far apart to put the screws.

Very narrow frames (under about 9 mm) may leave no room. The build then says "No room for keyholes", and the piece should be hung with Command strips.

## Printing (Bambu Lab A1)

> The settings below become the seeded "Honeycomb" process and "Matte black PLA" filament print profiles (P2.10 spike), so every quote and order is sliced with them.

### The part

- One colour: black. Frame and honeycomb are a single part (or two panels for big sizes).
- The **front face is at z = 0**, already flat on the bed. No supports are needed.
- The lattice is 2.5 mm thick and the frame 6 mm deep. The thinnest walls are 0.8 mm (face) and 0.9 mm (background).
- Expect about 80–95 g of PLA for a Medium rectangle with the seeded profiles (the sliced figures in `slicer/calibration_honeycomb.csv`; the README in the zip gives the solid-volume grams per part).

### Import into Bambu Studio

- **One panel:** drag in the `.stl` and centre it.
- **Two panels:** import each panel onto its own plate (each fits the bed), and the joiner plate twice. Sliced together, the joiners can go on the same plate as a panel.
- Don't scale. The sizes are exact.

### Recommended settings

| Setting | Value | Why |
|---|---|---|
| Filament | Matte black PLA, dried at about 50 °C for 6 h | Matte hides layer lines; dry filament avoids stringing |
| Plate | Textured PEI (matte front) or smooth PEI (glossy front) | The plate surface becomes the front finish |
| Nozzle / bed | 210–220 °C / 55–60 °C | |
| Layer height | 0.20 mm, first layer 0.20 mm | |
| Wall generator | **Arachne**, **Detect thin walls ON** | Essential for the 0.8 mm walls |
| Walls / infill | 2 walls, 3 bottom layers, 15% gyroid | Bottom layers are the front face |
| First layer line width | 0.42 mm | The default is wider and can close small face cells |
| Elephant foot compensation | 0.15–0.2 mm | Keeps the front holes open |
| Outer wall speed | 60–80 mm/s | Cleaner walls |
| Inner wall speed | about 120 mm/s | |
| First layer speed | 30 mm/s | |
| Slow down for overhangs | ON | |
| Avoid crossing walls | **ON** | Thousands of holes; stops strings across the face |
| Wipe while retracting | ON (default retraction) | |
| Part cooling | 100% after the first layers | |

Save these as a filament + process preset called "Honeycomb" so every order uses them.

### Before you press print

1. **Preview layer 1:** the face cells should be open, not sealed. If they're sealed, raise elephant foot compensation or lower the first-layer flow slightly.
2. **Thin-wall check:** walls should look continuous in the preview with no gaps.
3. **Placement:** centre it. Big pieces use most of the plate, so only add a brim if the corners lift.

### Precautions

- **Warping:** keep the printer away from fans, AC and open windows. Clean the plate with dish soap. Use glue stick or mouse ears if corners lift.
- **Removal:** let the plate cool completely, flex it, and peel slowly from one corner. A thin lattice bends if pulled fast.
- **Strings:** a quick pass of a heat gun or lighter removes them. Never sand the front.
- **Keyholes:** check both slots are clear of strings.

### Two-panel assembly

1. Dry-fit the two panels on a flat table, front face down.
2. Glue the joint edge with CA (super) glue and hold for 30 seconds.
3. Glue one joiner plate across the seam on the back of the frame at each end of the joint (top and bottom for left/right panels; left and right for top/bottom panels).
4. Let it cure for 10 minutes before hanging.

### Hanging

- Two screws or nails about 3 mm thick, heads **no wider than 6 mm**.
- Screw spacing is in `README.txt` (e.g. "Hang on two screws 151.2 mm apart"). Use a spirit level.
- Leave about 3 mm of each screw sticking out, hang the piece over the screw heads, and slide it down to lock.
- Frames with no room for keyholes: use two Command picture-hanging strips on the back of the frame.

### Quality checklist before shipping

- [ ] No strings across the face
- [ ] Face cells open and even, no blobs
- [ ] Frame edges clean, corners not lifted
- [ ] Keyholes clear; it hangs flat on a test screw
- [ ] Two-panel joint is flush and both joiners are glued
- [ ] Photo of the finished piece on a white wall for the client (and for your Instagram, with their permission)
