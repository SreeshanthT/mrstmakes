# Store

The customer-facing lithophane store (phase 2): pick a size, add a photo, see the backlit 3D preview, get the price, order. React + Vite + TypeScript with the same tooling as `admin/`, plus `three` for the preview and `react-easy-crop` for cropping. It talks only to the public store API (`/api/v1/store/`, docs/06 "Public store API"); customers do not log in.

## Run

```bash
cd backend && python manage.py runserver      # the API on :8000
cd store && npm install && npm run dev        # the store on http://localhost:5174
```

In development Vite forwards `/api` and `/media` to Django, so the browser sees one origin and needs no CORS. In production the store is static files. When the API is on another origin, set `VITE_API_BASE` (for example `https://api.mrstmakes.com/api/v1`) at build time and list the store's origin in the backend's `STORE_ALLOWED_ORIGINS`.

| Script | What it does |
|---|---|
| `npm run dev` | Dev server on port 5174 (the admin panel uses 5173) |
| `npm run build` | Typecheck and build to `dist/` |
| `npm run typecheck`, `npm run lint`, `npm test` | The checks `scripts/ci.sh` runs |

Colours, fonts and spacing come from `branding/colors.css`.

## Layout

| Path | What is in it |
|---|---|
| `src/api/` | `client.ts` (fetch, the shared error shape as `ApiError`), `types.ts` |
| `src/App.tsx` | The shell: sizes, then the builder for the chosen size |
| `src/pages/Create/` | The builder: `SizePicker` (switch size, the photo is kept and re-cropped), `PhotoStep` (photo, crop locked to the size, brightness and contrast), `EstimatePanel` (the instant price from the model's volume and detail, `POST /store/lithophane/estimate/`, debounced 300 ms; plain messages for throttling, a bad estimate and network trouble) |
| `src/preview/` | The 3D preview (loaded only once there is a model, three.js is large): `LithophaneMesh.ts` (the panel from the heightmap, thinned to about 300 points a side for the screen), `materials.ts` (white PLA, and the **Light on** shader: light through ≈ `exp(-k·(t − t_min))`, warm), `backlit.ts` (the same look as a flat picture: the `preview` upload, `renderPreviewPng`, and the view for browsers without WebGL), `PreviewCanvas.tsx` (orbit controls, draws only when something moves) |
| `src/heightmap/` | `geometry.ts` (docs/05 "Lithophane geometry" in TypeScript, with a port of Pillow's Lanczos resize so the browser matches the server), `heightmap.worker.ts` (builds the model off the main thread from the cropped JPEG it exports, at most 2400 px, decoded again: the same pixels the server will slice), `useHeightmap.ts`, and `parity.test.ts`, which runs the backend's fixtures (`backend/apps/production/tests/fixtures/lithophane/`) and requires their volumes within 1 % (today they match exactly) |
| `src/test/` | Vitest setup and a `fetch` stub (`mockApi`) |
