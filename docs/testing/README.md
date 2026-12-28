# Testing

This guide describes how to run Mission Control tests locally.

## Quick start (repo root)

```bash
make setup
make check
```

`make check` is the closest thing to “CI parity”:

- backend: lint + typecheck + unit tests (with scoped coverage gate)
- frontend: lint + typecheck + unit tests (Vitest) + production build

## Backend tests

From repo root:

```bash
make backend-test
make backend-coverage
```

Or from `backend/`:

```bash
cd backend
uv run pytest
```

Notes:

- Some tests may require a running Postgres (see root `compose.yml`).
- `make backend-coverage` enforces a strict coverage gate on a scoped set of modules.

## Frontend tests

From repo root:

```bash
make frontend-test
```

Or from `frontend/`:

```bash
cd frontend
npm run test
npm run test:watch
```

## End-to-end (Cypress)

The frontend has Cypress configured in `frontend/cypress/`.

Typical flow:

1) Start the stack (or start backend + frontend separately)
2) Run Cypress

Example (two terminals):

```bash
# terminal 1
cp .env.example .env
docker compose -f compose.yml --env-file .env up -d --build
```

```bash
# terminal 2
cd frontend
npm run e2e
```

If the frontend runs with `npm run dev` instead of the compose stack, you can
warm it up first. `next dev` compiles each route on its first request, so
without a warm-up that compile time counts against the first spec that visits
the route:

```bash
cd frontend
npm run e2e:warm   # requests every route the suite visits, prints timings
npm run e2e
```

`e2e:warm` exits 1 and names the route if a route or one of its assets fails.
It only requests paths on a loopback dev server (`--base-url` or
`CYPRESS_BASE_URL` must be `localhost`, `127.0.0.1` or `[::1]`). The route list
lives in `frontend/scripts/warm-dev-routes.mjs`; a unit test fails when a spec
visits a route that is not on it. Warming does not fix the page-load stall in
Cypress's Chrome network path described below; for local mock runs, use
`npm run e2e:local-http1` after the warm-up.

Or run interactively:

```bash
cd frontend
npm run e2e:open
```

### Local mock runs that stall on page load (temporary)

On Cypress 16.5.1 with Chrome, a local mock run can sometimes stall on page load. The page loads, but a script never finishes, so `cy.visit()` waits for the `load` event until it times out. Evidence points to Cypress's native network path, which intercepts response bodies over the Chrome DevTools Protocol (upstream issue [cypress-io/cypress#35816](https://github.com/cypress-io/cypress/issues/35816), similar to [#34969](https://github.com/cypress-io/cypress/issues/34969)).

For local runs against the mock stack only, you can opt in to Cypress's older proxy network path. Set the same explicit local values in both terminals, and start the dev server yourself from this checkout:

```bash
# terminal 1: frontend dev server for the local mock stack
cd frontend
NEXT_PUBLIC_AUTH_MODE=local NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

```bash
# terminal 2: Cypress with forceHttp1
cd frontend
NEXT_PUBLIC_AUTH_MODE=local NEXT_PUBLIC_API_URL=http://localhost:8000 npm run e2e:local-http1 -- --browser chrome
```

On Windows PowerShell, set `$env:NEXT_PUBLIC_AUTH_MODE = "local"` and `$env:NEXT_PUBLIC_API_URL = "http://localhost:8000"` in each terminal first.

The script passes `--config forceHttp1=true` and pins `baseUrl` to a loopback URL for that run only. Before it starts Cypress, it checks the following, and names the variable, file or argument position in any error without printing values:

- `NEXT_PUBLIC_AUTH_MODE` must be set to `local`, and `NEXT_PUBLIC_API_URL` must be set to a loopback URL with no credentials, query or fragment. Leaving them unset is refused.
- It refuses when `CI` or `GITHUB_ACTIONS` is set, when any Clerk key, secret or token variable is set, when a `CYPRESS_*` override is set (only `CYPRESS_CACHE_FOLDER`, `CYPRESS_RUN_BINARY`, `CYPRESS_INSTALL_BINARY`, `CYPRESS_VERIFY_TIMEOUT` and a loopback `CYPRESS_BASE_URL` are allowed), when `ELECTRON_EXTRA_LAUNCH_ARGS` is set, or when `cypress.env.json` exists.
- It reads the `frontend/.env`, `.env.development`, `.env.local` and `.env.development.local` files that `next dev` loads, and refuses if one sets a Clerk key, an auth mode other than `local`, or an API URL that is neither `auto` nor loopback.
- It accepts only `--browser`, `--spec`, `--headed` and `--headless`, so it cannot add other config, env values or Cypress Cloud recording.

It cannot check a dev server that is already running, because that server keeps its own environment. Only use this with a dev server you started as shown above.

`npm run e2e`, `cypress.config.ts` and CI are unchanged and keep Cypress defaults, so CI still tests the native network path. The older path sends traffic as HTTP/1.1 through Cypress's proxy, so these runs do not cover HTTP/2 or the native network path. `forceHttp1` is deprecated in Cypress 16, and Cypress prints a warning on each run. Remove this script once a Cypress release fixes #35816 and `npm run e2e` runs clean locally without it.
