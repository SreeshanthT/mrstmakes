# Store

The customer-facing lithophane store (phase 2): pick a size, add a photo, see the backlit 3D preview, get the price, order. React + Vite + TypeScript with the same tooling as `admin/`, plus `three` for the preview and `react-easy-crop` for cropping. It talks only to the public store API (`/api/v1/store/`, docs/06 "Public store API"); customers do not log in.

## Run

```bash
cd backend && python manage.py runserver      # the API on :8000
cd store && npm install && npm run dev        # the store on http://localhost:5174
```

In development Vite forwards `/api` and `/media` to Django, so the browser sees one origin and needs no CORS. In production the store is static files, **served with a fallback to `index.html` for every path** (as Vite's dev server does): the order page `/orders/<token>` (the link in the confirmation email), `/designs` and `/privacy` are pages of the app, not files. The bucket's CORS rule must also allow `GET` from the store's origins: the designs page reads the artwork in the browser to build its 3D preview (without it, the plain picture is shown). When the API is on another origin, set `VITE_API_BASE` (for example `https://api.mrstmakes.com/api/v1`) at build time and list the store's origin in the backend's `STORE_ALLOWED_ORIGINS`.

Settings, read at build time:

| Variable | Meaning |
|---|---|
| `VITE_API_BASE` | Where the API is, default `/api/v1` (same origin) |
| `VITE_TURNSTILE_SITEKEY` | Cloudflare Turnstile site key for creating a quote or an order. Empty (the dev server, the local Docker stack): the backend's development token is sent, which the server accepts only with `TURNSTILE_ALLOW_FAKE` (on by default with `DJANGO_DEBUG`) and no Turnstile secret. A live API refuses it (400 `captcha_failed`) and logs that the store was built without this key |
| `VITE_WHATSAPP_NUMBER` | Number for "Order on WhatsApp instead" when a quote fails, and for "Message us" when a quote is already ordered with other details, e.g. `919876543210`; the links are hidden when empty |

| Script | What it does |
|---|---|
| `npm run dev` | Dev server on port 5174 (the admin panel uses 5173) |
| `npm run build` | Typecheck and build to `dist/` |
| `npm run typecheck`, `npm run lint`, `npm test` | The checks `scripts/ci.sh` runs |

Colours, fonts and spacing come from `branding/colors.css`.

## Layout

| Path | What is in it |
|---|---|
| `src/api/` | `client.ts` (fetch, the shared error shape as `ApiError`), `types.ts`, `quotes.ts`, `orders.ts` |
| `src/App.tsx`, `src/navigate.ts` | The shell picks the page by path (no router library: `goTo` pushes the path and the shell follows `popstate`): `/orders/<token>`, `/privacy`, else the shop (sizes, then the builder for the chosen size) |
| `src/pages/Create/` | The builder: `SizePicker` (switch size, the photo is kept and re-cropped), `PhotoStep` (photo, crop locked to the size, brightness and contrast), `EstimatePanel` (the instant price from the model's volume and detail, `POST /store/lithophane/estimate/`, debounced 300 ms; plain messages for throttling, a bad estimate and network trouble) |
| `src/preview/` | The 3D preview (loaded only once there is a model, three.js is large): `LithophaneMesh.ts` (the panel from the heightmap, thinned to about 300 points a side for the screen), `materials.ts` (white PLA, and the **Light on** shader: light through ≈ `exp(-k·(t − t_min))`, warm), `backlit.ts` (the same look as a flat picture: the `preview` upload, `renderPreviewPng`, and the view for browsers without WebGL), `PreviewCanvas.tsx` (orbit controls, draws only when something moves) |
| `src/pages/Create/QuoteStep.tsx`, `QuoteStatus.tsx` | **Continue**: consent, Turnstile, the quote (`POST /store/lithophane/quotes/`), the cropped photo and the lit preview PUT straight to storage (fresh links tried once if an upload fails, nothing is sliced after a failed upload), submit, then the status every 3 s until the final price; a price more than 10 % above the estimate needs **Accept**. The quote token is kept in `sessionStorage`, so a reload resumes it |
| `src/heightmap/` | `geometry.ts` (docs/05 "Lithophane geometry" in TypeScript, with a port of Pillow's Lanczos resize so the browser matches the server), `heightmap.worker.ts` (builds the model off the main thread from the cropped JPEG it exports, at most 2400 px, decoded again: the same pixels the server will slice), `useHeightmap.ts`, and `parity.test.ts`, which runs the backend's fixtures (`backend/apps/production/tests/fixtures/lithophane/`) and requires their volumes within 1 % (today they match exactly) |
| `src/pages/Checkout/` | `CheckoutForm` (details, consent, Turnstile, `POST /store/orders/`, then Razorpay; **Pay now** checks the order first and reopens the same payment; the placed order is kept in `sessionStorage` so a reload offers Pay now), `validate.ts` (the server's rules: Indian mobile, 6-digit PIN), `checkoutSession.ts` |
| `src/razorpay.ts` | Razorpay Checkout: loads `checkout.js` once, 15-minute window, resolves `paid` from the handler, else on close `failed` (an attempt failed) or `dismissed` |
| `src/pages/OrderStatus/` | The order page: checks every 3 s while unpaid (Razorpay's word may still be on its way), up to 10 minutes |
| `src/pages/Privacy.tsx` | Privacy and terms (photo use and deletion, payment) |
| `src/pages/Designs/`, `src/api/designs.ts` | **Shop designs** (`/designs`): the ready-made designs on sale (`GET /store/designs/`), each with its sizes and prices, a live backlit preview (`DesignPreview`: the artwork fetched, centre-cropped like the server, `heightmap/crop.ts`, through the same worker) and **Order** (a design quote, ready at once, then the usual checkout) |
| `src/test/` | Vitest setup and a `fetch` stub (`mockApi`) |
