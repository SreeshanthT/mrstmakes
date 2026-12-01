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
| `src/App.tsx` | The shell; the photo builder screens grow from here |
| `src/test/` | Vitest setup and a `fetch` stub (`mockApi`) |
