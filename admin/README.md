# Admin panel

The React admin panel for Mr. ST Makes staff. It talks to the Ops core API (`/api/v1/`) with the same token login, and it starts with the production screens: printers, spools and print batches.

| | |
|---|---|
| Stack | Vite, React, TypeScript (strict), plain CSS |
| Tests | Vitest, React Testing Library, jsdom |
| Brand | Colours, fonts and spacing come from [`../branding/colors.css`](../branding/colors.css) |

## Run it

Start the backend on `127.0.0.1:8000` first (see the [root README](../README.md)), then:

```bash
npm ci
npm run dev          # http://localhost:5173, /api is forwarded to Django
```

## Sign in and roles

Staff sign in with their Ops core username and password (`POST /api/v1/auth/login/`). The token is kept in the browser's `localStorage` and sent as `Authorization: Token <key>`; a saved token is checked with `GET /api/v1/me/` when the panel opens, and any 401 ends the session and shows the login page.

| Role | In this panel |
|---|---|
| Owner | Every production screen, including cost figures |
| Production | Production screens without costs |
| Packing, Support | A "no access yet" page (their screens come later) |

## Screens

| Screen | Owner | Production |
|---|---|---|
| Production (home) | Printing now, printers, low stock with "print N more" and a plan link, low spools, rejects (30 days), ledger check, orders, stock value | Same, without orders, stock value and unit costs |
| Printers | List, add, edit, including the wear figures (purchase cost, parts budget, resale value, life hours) and the wear per print hour | List without costs |
| Spools | List with cost per kg, add, edit; spools under the low-filament setting are highlighted | List without cost per kg, add, edit |
| Batches | List filtered by status, with pages; plan a batch (quantity, or approved lithophane units for made-to-order products) | Same |
| Batch page | Start, finish (end time and grams per spool), QC (good and rejected counts with shelf location, or failed lithophane units), cancel; cost panel (filament, electricity, wear, per good unit) | Same, without the cost panel |

Grams left is never typed in: a new spool starts full and only batches reduce it.

## Code layout

| Folder | What is in it |
|---|---|
| `src/api/` | Typed `fetch` client, `ApiError` (the shared error shape), field-error helpers |
| `src/auth/` | Session (`AuthProvider`), token storage, route guard, role rules |
| `src/layout/` | App shell: header and side menu |
| `src/pages/` | Screens, one folder per area (`dashboard/`, `printers/`, `spools/`, `batches/`) |
| `src/hooks/` | `useApiData`: load, error, reload |
| `src/ui/` | Shared pieces: Button, Field, ErrorBanner, Table, StatusBadge, Loading |
| `src/test/` | Fake API and render helpers for tests |

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with hot reload |
| `npm run typecheck` | TypeScript check |
| `npm run lint` | ESLint |
| `npm test` | Tests once (`npm run test:watch` to keep running) |
| `npm run build` | Production build into `dist/` |

`scripts/ci.sh` runs typecheck, lint, tests and build after the backend checks.
