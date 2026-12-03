# Slicer spike (issue #152)

Can the server slice a customer's lithophane headless, how long does it take, and how close can an instant estimate get? This folder is a time-boxed proof, not production code. Measured Nov 30, 2026 on the owner's PC (Docker Desktop, 12 CPUs, 8 GB given to Docker).

| File | What it is |
|---|---|
| `Dockerfile` | Ubuntu 24.04 + OrcaSlicer **v2.4.2** Linux AppImage (pinned by version and SHA-256), extracted, CLI as entrypoint |
| `flatten_profiles.py` | Turns the OrcaSlicer system presets into self-contained JSON in `profiles/` |
| `profiles/` | The base presets (copied into `backend/apps/production/slicer_profiles/`; a test keeps the two identical). What slicing uses lives in the database as versioned slicer profiles (docs/05 "Slicer profiles"), seeded from: `machine_a1_0.4.json` (Bambu Lab A1, 0.4 nozzle), `filament_pla.json` (Bambu PLA Basic @BBL A1), `process_lithophane.json` (0.12 mm Fine @BBL A1 + 100 % infill, zig-zag, no supports, 5 mm brim) |
| `calibrate.py` | Builds sample lithophanes, slices them in the container, fits the estimate |
| `calibration.csv` | The 23 calibration slices |

## Result: it works

```bash
docker build -t msm-slicer slicer/
# (re)generate the profiles from the presets inside the image
docker run --rm -v "$PWD/slicer/profiles:/out" --entrypoint python3 msm-slicer /opt/flatten_profiles.py /out
# slice one STL; the sliced file is out/sliced.3mf, the CLI's summary out/result.json
docker run --rm -v "$PWD/slicer/profiles:/profiles:ro" -v "$PWD/work:/work" msm-slicer \
  --slice 0 --arrange 1 --orient 0 \
  --load-settings "/profiles/machine_a1_0.4.json;/profiles/process_lithophane.json" \
  --load-filaments /profiles/filament_pla.json \
  --outputdir /work/out --export-3mf sliced.3mf /work/model.stl
```

On Windows Git Bash, prefix with `MSYS_NO_PATHCONV=1` and use `$(pwd -W)`.

The `.3mf` carries `Metadata/slice_info.config` with `prediction` (seconds) and `used_g`, the same file the printer bridge already reads, so `msm_bridge.slice_info.read_estimate` parses it unchanged.

### Backend integration test (#154)

`apps/production/slicer.py` runs the same command. Its real-slicer test is skipped unless `SLICER_BIN` is set; run it inside the image (the repo mounted read-only):

```bash
docker run --rm -v "$PWD:/repo:ro" -w /repo/backend \
  -e SLICER_BIN=/opt/orca/AppRun -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint sh msm-slicer -c 'python3 -m venv /tmp/v && /tmp/v/bin/pip install -q -r requirements.txt \
    && /tmp/v/bin/python manage.py test apps.production.tests.test_slicer'
```

On the shop PC it also runs against the installed Bambu Studio:
`SLICER_BIN="C:/Program Files/Bambu Studio/bambu-studio.exe" python manage.py test apps.production.tests.test_slicer`.

### Blockers met (all solved)

1. **Missing libraries:** the AppImage needs `libsm6`, `libice6` and `libmspack0t64` besides GL/GTK/WebKit. They are in the Dockerfile now.
2. **Profile inheritance:** the CLI does not resolve `inherits`, so `flatten_profiles.py` merges each preset's chain into one file.
3. **Error -17, "process not compatible with printer":** the CLI takes the printer's system name from `inherits` unless the machine profile says `"from": "system"`. The flattened machine profile is the system preset unchanged, so it is marked `system`. The process and filament profiles list `Bambu Lab A1 0.4 nozzle` in `compatible_printers`.
4. **No display:** `glfwInit ... Failed to detect any supported platform` is logged. Only the plate thumbnail is skipped; slicing works. No Xvfb needed.

### Open points for production

- **`printer_model_id` is empty** in the sliced file. OrcaSlicer looks for it in `profiles/BBL/machine_full/`, which its BBL profiles lack. Before sending a quote's `.3mf` straight to the A1, check that the printer and the bridge accept it. If not, set `printer_model_id` to the A1's id in `slice_info.config` after slicing.
- **OrcaSlicer vs Bambu Studio:**
  - Bambu Studio's own CLI (installed on the shop PC) gives **5 % more time and 3 % more grams** on the same model and profiles: 259 min and 37.6 g against 246 min and 36.4 g for the astronaut 100×150 at 0.4 mm.
  - Bambu Studio is what the shop prints with, and its CLI reports peak RAM and fills the printer model.
  - Its Linux AppImage drops into the same Dockerfile. That swap is worth doing when the production slicer runner is built (#154). The fitted numbers below would then be re-run with `calibrate.py`.

## Calibration

> **Recalibrating after a profile change (#241).** The fit below is now repeatable from the app:
> `python manage.py calibrate_estimate lithophane` slices the calibration set (`backend/apps/production/calibration/`) with the current default print profiles, fits the estimate settings and saves them (`--dry-run` to only look). Run it where the slicer is, e.g. `docker compose run --rm slicer python manage.py calibrate_estimate lithophane` (about 10 slices, 20–30 min). The Settings page shows when the profiles changed since the last run. `calibrate.py` below stays as the record of the spike.

23 slices across 12 real photos (scikit-image samples) and 3 synthetic edge cases (all white, all black, a gradient), at 5 sizes from 80×80 to 200×250 mm:
- the model: thickness `0.8 + (1 − luma) × 2.2` mm, a 3 mm full-thickness border, 0.25 mm per pixel
- printed **standing up** (picture height = print height), as lithophanes usually are for detail.

**Grams: easy.** `grams = volume_cm3 × 1.24 × flow` with **flow = 0.9639**, mean error **0.5 %**, max 2.2 %.

**Minutes: needs an image-detail term.** A busy photo prints much slower than a smooth one of the same weight, because each layer is one row of the picture and the walls follow every bump. For example, at 100×150 the gradient took 177 min and the camera photo 284 min, for the same 36 g.

| Formula | Fitted coefficients | Mean error | Max error |
|---|---|---|---|
| `a + b·grams + c·layers` | a 30.08, b 3.843, c 0.02782 | 26.6 % | 129 % |
| `a + b·grams + c·layers + d·detail_mm` | a −9.112, b 1.881, c 0.04686, d 0.01194 | **9.8 %** | 30.7 % |

- `layers = picture height / 0.12`.
- `detail_mm` is the thickness change summed along every pixel row of the **whole heightmap, border included** (the step from the 3 mm border into the picture counts), at 0.25 mm per pixel (`calibrate.detail_mm`). The browser must compute the same quantity, border included; the all-white sample's 4 294 comes from the border alone. The browser already has the heightmap, so it can send this number with the volume.
- The biggest misses are the synthetic cases (gradient 80×80, white, black). Real photos stay within 20 %.
- The scale of `detail_mm` depends on the pixel size, so the estimate must compute it at the calibration pixel size.
- **For the estimate issues (#156, #161):** the estimate input needs `detail_mm` as well as the volume. The final price always comes from the real slice anyway.

## Production fit (#156): 0.4 mm per pixel, production geometry

The same 23 samples were rebuilt with `backend/apps/production/lithophane_geometry.py` at 0.4 mm per pixel, which is what the store uses, and sliced again. The data is in `calibration.csv`; the first spike run is kept in `calibration_spike_0.25mm.csv`.

- **Grams:** flow = **0.9643**, error 0.5 % mean, 2.0 % max.
- **Minutes:** `a + b·grams + c·layers + d·detail_mm`, fitted as a −4.47218, b 1.87854, c 0.04832, d 0.01857. Error **8.5 % mean**, 25 % max; on real photos only, 6.4 % mean and 18 % max.
- **Without the detail term:** 24.2 % mean, 103 % max.
- **Defaults and retuning:** these are the defaults of the `lithophane_*` settings (docs/05 "Lithophane estimate"). After a profile change, rerun `python slicer/calibrate.py` and enter the new values in Settings.
- **Slice time and RAM:** at 0.4 mm every sample sliced in at most **248 s** (the Hubble photo, 200×250), with at most **2.2 GB** peak RAM. Small panels take 5–35 s.

The estimate below comes from `estimate_lithophane` with those defaults, compared with each real slice:

| Sample | Sliced min | Estimate min | Error | Sliced g | Estimate g | Error |
|---|---|---|---|---|---|---|
| astronaut_100x150 | 247 | 263 | +6.5 % | 36.8 | 37.1 | +0.6 % |
| astronaut_150x200 | 411 | 443 | +7.8 % | 73.0 | 73.4 | +0.7 % |
| astronaut_200x250 | 590 | 631 | +6.9 % | 120.6 | 121.3 | +0.6 % |
| astronaut_150x100 | 216 | 229 | +6.0 % | 37.4 | 37.4 | -0.1 % |
| astronaut_80x80 | 130 | 132 | +1.5 % | 16.5 | 16.5 | -0.3 % |
| camera_150x200 | 440 | 439 | -0.2 % | 71.6 | 71.5 | -0.2 % |
| coffee_200x250 | 471 | 516 | +9.6 % | 131.8 | 131.8 | +0.0 % |
| chelsea_150x100 | 200 | 194 | -3.0 % | 37.6 | 37.4 | -0.4 % |
| rocket_80x80 | 105 | 86 | -18.1 % | 19.4 | 19.2 | -1.0 % |
| cat_100x150 | 232 | 235 | +1.3 % | 38.4 | 38.5 | +0.3 % |
| immunohistochemistry_150x200 | 484 | 464 | -4.1 % | 62.7 | 63.1 | +0.6 % |
| hubble_deep_field_200x250 | 804 | 718 | -10.7 % | 169.9 | 169.6 | -0.2 % |
| coins_150x100 | 247 | 254 | +2.8 % | 40.2 | 40.2 | +0.0 % |
| page_80x80 | 129 | 152 | +17.8 % | 13.3 | 13.3 | +0.1 % |
| retina_100x150 | 183 | 171 | -6.6 % | 38.1 | 38.2 | +0.2 % |
| moon_150x200 | 285 | 285 | +0.0 % | 75.9 | 76.1 | +0.3 % |
| white_200x250 | 295 | 251 | -14.9 % | 56.9 | 55.8 | -2.0 % |
| black_150x100 | 117 | 137 | +17.1 % | 54.5 | 53.8 | -1.3 % |
| gradient_100x150 | 179 | 148 | -17.3 % | 36.5 | 36.4 | -0.3 % |
| gradient_150x200 | 246 | 244 | -0.8 % | 71.4 | 71.4 | -0.1 % |
| gradient_200x250 | 317 | 362 | +14.2 % | 117.9 | 117.8 | -0.0 % |
| gradient_150x100 | 127 | 123 | -3.1 % | 36.6 | 36.3 | -0.7 % |
| gradient_80x80 | 96 | 72 | -25.0 % | 16.1 | 15.9 | -1.0 % |
| **Mean (absolute)** | | | **8.5 %** | | | **0.5 %** |

Max error: minutes 25.0 %, grams 2.0 %. Real photos only (no white, black, gradient): minutes mean 6.4 %, max 18.1 %.

## Slice time and memory

| Size (mm) | Triangles at 0.25 mm/px | Slice time | Peak RAM (range) |
|---|---|---|---|
| 80×80 | 0.4 M | 9–16 s | 0.27–0.48 GB |
| 100×150, 150×100 | 1.0 M | 35–71 s | 0.33–0.96 GB |
| 150×200 | 1.9 M | 165–233 s | 0.69–1.84 GB |
| 200×250 | 3.2 M | 510–939 s | 0.8–3.0 GB (only the busiest photo reached 3 GB) |

At **0.4 mm per pixel** (the nozzle width, so no printable detail is lost in practice):
- the worst sample (Hubble, 200×250) slices in **258 s** instead of 939 s, with 2.2 GB peak RAM instead of 3.0 GB;
- the astronaut 100×150 slices in 22 s instead of 53 s;
- grams are unchanged;
- the predicted print time is 5–13 % shorter, because there are fewer tiny moves.

**Recommendation:** build production models at 0.4 mm per pixel, refit the formula at that resolution in #156, and plan for:
- final quotes in under 30 s for small panels, and up to about 5 min for the largest;
- the slicer worker needing **up to about 3 GB per slice**. Run it with concurrency 1, on a host with at least 4 GB of RAM. This is the input to the hosting decision (#36, #190).

## Decision: where slicing runs

- **The image:** a separate Celery worker image. It holds the backend code and the slicer and listens on its own `slicer` queue with concurrency 1.
- **The rest:** the web app and the default worker stay small, and only this worker needs the large image and RAM.
- **Built as:** the `worker` target of `slicer/Dockerfile` (`docker build --build-context backend=backend --target worker -t msm-slicer-worker slicer/`); `docker-compose.yml` runs it as the `slicer` service. The default target is still the plain CLI.
- **Development:** without a broker the slice runs inline, as planned in #164.

## Print time note

The predicted print times are long: 2–4 h for small panels, 4–15 h for 200×250. That is normal for standing lithophanes at 0.12 mm. The landing page and the store should show a turnaround that allows for it (#189).

## Honeycomb (#243)

`calibrate_honeycomb.py` builds honeycomb wall-art pieces with the production engine (`backend/apps/honeycomb/engine.py`, on the host with `backend/requirements-honeycomb.txt`), then slices every part in this container with the seeded **Honeycomb 0.20 mm** process and **Matte black PLA** filament profiles. Those profiles are the old app's printing guide as overrides on the flattened `process_standard_0.20.json` ("0.20mm Standard @BBL A1", with `brim_type: no_brim` added) and `filament_pla_matte.json` ("Bambu PLA Matte @BBL A1"). A sliced file was checked: no brim, fan at 100 %, Arachne and gyroid. A two-panel piece counts its joiner twice.

```bash
python slicer/calibrate_honeycomb.py          # writes slicer/calibration_honeycomb.csv and prints the fit
python slicer/calibrate_honeycomb.py --fit    # refit from the CSV
```

**The set:** 17 builds (`calibration_honeycomb.csv`), 21 parts sliced in 556 s (about 26 s a part):
- all six default sizes, both orientations where allowed;
- one- and two-panel pieces;
- detail 1–5;
- a drawn single portrait, a drawn two-person portrait, and the store's sample photo (cut out with rembg).

The inputs are `engine.cell_stats`, which the browser computes the same way from its cells:
- `lattice_mm2`: the cells' solid area inside the art;
- `frame_mm2`: the frame ring;
- `wall_mm`: the hole edges plus the outer outline.

| Formula | Fitted | Mean error | Max error |
|---|---|---|---|
| `grams = k_l · lattice_mm2 · 2.5/1000 + k_f · frame_mm2 · 3.5/1000` | k_l 1.27046, k_f 0.97112 | **1.0 %** | 2.8 % |
| `minutes = a + b · grams + c · wall_mm` (with the estimated grams) | a 6.0478, b 1.03571, c 0.013887 | **5.8 %** | 13.4 % |

The lattice factor (1.27 g/cm³) is close to the matte PLA's 1.32, because the 2.5 mm lattice prints almost solid. The frame factor is **fitted for the whole frame ring**: `frame_mm2 × 3.5 mm` is only its scaling volume. The ring is 6 mm tall, and its lower 2.5 mm is in neither term, so 0.97 is not a fill density. It works out to about 0.57 g/cm³ over the real height, with 15 % gyroid inside 2 walls. Changing `FRAME_T` or `LATTICE_T` means fitting again.

These are the defaults of the `honeycomb_*` estimate settings (Settings → Honeycomb). The worst minute error is `large-landscape-d1-one` (two panels, coarsest detail, 368 min). Close behind are `circle-portrait-d4-two` (12.1 %) and `medium-portrait-d1-photo-sweep` (11.7 %). Long, detailed builds fit well: the two-panel Large at detail 5 is within 3.5 %. The final price always comes from the real slice (#247).
