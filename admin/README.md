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

One panel serves every role. What a user sees follows their Django permissions from `/me/` (`src/auth/permissions.ts`), not the role name, so a role changed in Django admin changes the panel too:

- the panel opens with `production.view_printbatch`, `catalog.view_product` and `catalog.view_printer` (every screen reads them); without them the user sees a "no access yet" page;
- each menu item and screen needs its view permission, and a screen opened by URL without it shows "No access";
- buttons follow their permission: Plan batch (`add_printbatch`), Start, Finish and Cancel (`run_printbatch`), QC (`qc_printbatch`), add and edit spool, add and edit printer (also `core.view_costs`, since the printer form holds the cost figures);
- cost figures and the cost panel need `core.view_costs`.

With the default roles:

| Role | In this panel |
|---|---|
| Owner | Every screen, including cost figures |
| Production Manager | Production screens without costs; printers are read only; lithophane units (view, reject after QC) |
| Support | Orders (enter, confirm, cancel, add customers) and lithophane units (photo, preview, customer approval); lands on Orders |
| Packing | Orders, read only; lands on Orders |

## Screens

| Screen | Owner | Production Manager |
|---|---|---|
| Dashboard (home) | Printing now, printers, low stock with "print N more" and a plan link, low spools, rejects (30 days), ledger check, orders, stock value | Same, without orders, stock value and unit costs |
| Printers | List, add, edit, including the wear figures (purchase cost, parts budget, resale value, life hours) and the wear per print hour | List without costs |
| Lithophane sizes | The flat sizes the store offers, in store order, inactive ones marked; add and edit every field (product picker: unit-tracked lithophane products), no delete (untick Active). Thickness, border and the 256 mm limit are checked before sending; an edit sends only the changed fields. **Test slice** in the edit form slices a sample photo at the size like a customer quote and shows the price, print time, filament and a .3mf link (and the price steps for the Owner), so a size can be checked before it goes on sale. Needs `catalog.view_lithophanesize`, `add_` and `change_` for the buttons | List only |
| Spools | List with cost per kg, add, edit; spools under the low-filament setting are highlighted | List without cost per kg, add, edit |
| Batches | List filtered by status, with pages; plan a batch (quantity, or approved lithophane units for made-to-order products) | Same |
| Batch page | Start, finish (end time and grams per spool), QC (good and rejected counts with shelf location, or failed lithophane units), cancel; cost panel (filament, electricity, wear, per good unit) | Same, without the cost panel |
| Orders | List by status with search; New order (channel, marketplace order id unless WhatsApp, find or add a customer, items with optional price, shipping fee, payment); order page with Confirm (shows the stock shortfall) and Cancel after a confirm step, both sent with an `Idempotency-Key`, and the order's lithophane units. Needs `sales.view_salesorder`; the actions need their own permissions. Support and Packing see it too | Not shown |
| Lithophane | Units by status with search; unit page with the photo and preview, Photo upload (consent time, size, file), Preview upload, Customer approved (after a confirm step), Reject after QC (reason), and a Plan a batch link for an approved unit. Files go straight to the storage link the API answers with. Support uploads and approves | View and Reject after QC only |
| Users | Staff logins with role, active state and last sign-in. Add a user (username, name, email, role, password twice), and manage one: details and role, set a new password, deactivate or reactivate after a confirm step. Your own role and login cannot be changed here, and only a superuser manages a superuser. Needs `auth.view_user`, `add_user`, `change_user` | Not shown |
| Live printers (Printers, Dashboard, Batch page) | For printers connected through the printer bridge: online or offline, state, job, progress bar with time left and layers, temperatures and printer errors. Refreshed every 10 s while the page is visible (paused while a form is open). The printer form has a Connection section (type, IP, access code; the code is write-only) for `catalog.change_printer`. At Start, which spool feeds each filament number (optional); while printing, a "Printer now" panel; after the job, "From the printer" with end time, hours and grams, and a pre-filled Finish form when a person must confirm | Same, without the Connection section |
| Settings | Every Owner setting from `/settings/` in groups (Costs, Pricing, Stock, Printing, Lithophane, and Other for keys the panel does not know yet), with default, allowed range and who changed it last; one Save sends only the changed keys; errors show under each field; a group can be reset to its defaults. Needs `core.view_setting` to open, `core.change_setting` to save | Not shown |

Grams left is never typed in: a new spool starts full and only batches reduce it.

## Code layout

| Folder | What is in it |
|---|---|
| `src/api/` | Typed `fetch` client, `ApiError` (the shared error shape), field-error helpers |
| `src/auth/` | Session (`AuthProvider`), token storage, route guards, permission rules |
| `src/layout/` | App shell: header and side menu |
| `src/pages/` | Screens, one folder per area (`dashboard/`, `printers/`, `spools/`, `batches/`, `products/`, `orders/`, `lithophane/`, `lithophaneSizes/`, `reports/`, `users/`, `settings/`) |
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
