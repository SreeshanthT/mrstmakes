# Mr. ST Makes: landing page

Open `index.html` in a browser (no server needed). Fonts load from Google Fonts, so it needs internet.

- `index.html`, `style.css`: content and styling (colours come from `assets/colors.css`)
- `app.js`: bundled three.js scroll experience (source: `src/main.js` in the build project)
- Placeholders to update: `hello@mrstmakes.com` (contact button) and `instagram.com/mrstmakes` in `index.html`

The category explorer (`explorer.js`) has six cards. Lithophane art links to `lithophane/index.html`. Honeycomb wall art links to the store's `/honeycomb`, built from the `msm-store` meta in `index.html` (the stack's nginx rewrites it to `STORE_PUBLIC_URL`, as on the lithophane page).

## Lithophane page (`lithophane/`)

`lithophane/index.html` with `lithophane.css` and `lithophane.js` (no framework, no build): a before/after slider, how it works, the sizes with "from ₹X" and the published designs read live from the store API, a gallery of real prints and an FAQ (with FAQ structured data for search).

- **Settings**, in two `<meta>` tags at the top of `lithophane/index.html`: `msm-api` (the API, e.g. `https://api.mrstmakes.com/api/v1`) and `msm-store` (the store, e.g. `https://store.mrstmakes.com`; every "Order yours" link goes there).
- The API must allow the website's origin: add every origin the site is served from (e.g. both `https://mrstmakes.com` and `https://www.mrstmakes.com`, or redirect one to the other) to the backend's `STORE_ALLOWED_ORIGINS` (CORS on `/api/v1/store/` only). A missing origin quietly leaves the page on its fallback.
- **API down or slow (5 s):** the sizes section keeps its static text and button, the designs section stays hidden. New sizes and designs appear by themselves.
- **Images:** see `lithophane/img/README.md` (the hero's sample picture, and where real print photos go).

