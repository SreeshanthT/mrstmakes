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

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with hot reload |
| `npm run typecheck` | TypeScript check |
| `npm run lint` | ESLint |
| `npm test` | Tests once (`npm run test:watch` to keep running) |
| `npm run build` | Production build into `dist/` |

`scripts/ci.sh` runs typecheck, lint, tests and build after the backend checks.
