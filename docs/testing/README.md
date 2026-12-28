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

Or run interactively:

```bash
cd frontend
npm run e2e:open
```

### Local mock runs that stall on page load (temporary)

On Cypress 16.5.1 with Chrome, a local mock run can sometimes stall on page load. The page loads, but a script never finishes, so `cy.visit()` waits for the `load` event until it times out. Evidence points to Cypress's native network path, which intercepts response bodies over the Chrome DevTools Protocol (upstream issue [cypress-io/cypress#35816](https://github.com/cypress-io/cypress/issues/35816), similar to [#34969](https://github.com/cypress-io/cypress/issues/34969)).

For local runs against the mock stack only, you can opt in to Cypress's older proxy network path:

```bash
cd frontend
npm run e2e:local-http1 -- --browser chrome
```

This passes `--config forceHttp1=true` (and pins `baseUrl` to the loopback URL) for that run only.

- It refuses to run when `CI` or `GITHUB_ACTIONS` is set, when `CYPRESS_BASE_URL` or `NEXT_PUBLIC_API_URL` is not a loopback address, or when `NEXT_PUBLIC_AUTH_MODE` is set to anything other than `local`.
- It accepts only `--browser`, `--spec`, `--headed` and `--headless`, so it cannot add other config, env values or Cypress Cloud recording.
- `npm run e2e`, `cypress.config.ts` and CI are unchanged and keep Cypress defaults, so CI still tests the native network path.
- The older path sends traffic as HTTP/1.1 through Cypress's proxy, so these runs do not cover HTTP/2 or the native network path.
- `forceHttp1` is deprecated in Cypress 16, and Cypress prints a warning on each run. Remove this script once a Cypress release fixes #35816 and `npm run e2e` runs clean locally without it.
