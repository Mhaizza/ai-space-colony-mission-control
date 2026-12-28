// Opt-in, local-only Cypress run with `forceHttp1: true`.
//
// Why: on Cypress 16.5.1 with Chrome, the native network path (CDP Fetch
// response interception) sometimes never releases a script body, so the page
// never fires `load` and `cy.visit()` times out (upstream cypress-io/cypress
// #35816; similar #34969). `forceHttp1: true` makes Cypress use its older
// proxy network path instead, which avoided the stall in local mock runs.
//
// Limits, on purpose:
// - Only for the local mock E2E stack on loopback addresses. It needs an
//   explicit NEXT_PUBLIC_AUTH_MODE=local and a loopback NEXT_PUBLIC_API_URL,
//   and refuses CI, Clerk keys or secrets, Cypress overrides (CYPRESS_*,
//   cypress.env.json, ELECTRON_EXTRA_LAUNCH_ARGS) and any argument other than
//   --browser, --spec, --headed and --headless.
// - It cannot see the dev server's own environment. Start the dev server with
//   the same explicit variables (see docs/testing/README.md); it does check the
//   frontend .env files that `next dev` loads.
// - Error messages name the variable, file or argument position only, never a
//   value, so a URL or key that holds a secret is not printed.
// - `npm run e2e` and CI keep Cypress defaults (native network path). This
//   script does not change cypress.config.ts, timeouts, retries or assertions.
// - `forceHttp1` is deprecated in Cypress 16. Remove this script once a Cypress
//   release fixes #35816 and `npm run e2e` runs clean locally without it.
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export const DEFAULT_BASE_URL = "http://localhost:3000";
const FRONTEND_DIR = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const VALUE_FLAGS = new Set(["--browser", "-b", "--spec", "-s"]);
const BARE_FLAGS = new Set(["--headed", "--headless"]);
// Files `next dev` loads in development, lowest to highest precedence.
export const NEXT_DEV_ENV_FILES = [
  ".env",
  ".env.development",
  ".env.local",
  ".env.development.local",
];
// CYPRESS_* variables that only locate or verify the installed binary.
const ALLOWED_CYPRESS_VARS = new Set([
  "CYPRESS_CACHE_FOLDER",
  "CYPRESS_RUN_BINARY",
  "CYPRESS_INSTALL_BINARY",
  "CYPRESS_VERIFY_TIMEOUT",
]);
const BASE_URL_VARS = ["CYPRESS_BASE_URL", "CYPRESS_baseUrl"];
const CLERK_CREDENTIAL = /CLERK.*(KEY|SECRET|TOKEN)/i;

export function isLoopbackUrl(value) {
  // A comma would split the --config list, so refuse it.
  if (typeof value !== "string" || value.includes(",")) return false;
  let url;
  try {
    url = new URL(value);
  } catch {
    return false;
  }
  return (
    (url.protocol === "http:" || url.protocol === "https:") &&
    LOOPBACK_HOSTS.has(url.hostname) &&
    url.username === "" &&
    url.password === "" &&
    url.search === "" &&
    url.hash === ""
  );
}

function isSet(value) {
  return value !== undefined && value !== "";
}

function isTruthy(value) {
  return isSet(value) && value !== "0" && value !== "false";
}

// Returns why this run must not use forceHttp1; empty means allowed.
// Messages hold variable names only, never values.
export function checkEnv(env) {
  const problems = [];
  if (isTruthy(env.CI) || isTruthy(env.GITHUB_ACTIONS)) {
    problems.push(
      "CI or GITHUB_ACTIONS is set: CI keeps Cypress defaults, use `npm run e2e` there",
    );
  }
  if (env.NEXT_PUBLIC_AUTH_MODE !== "local") {
    problems.push("NEXT_PUBLIC_AUTH_MODE must be set to local");
  }
  if (!isLoopbackUrl(env.NEXT_PUBLIC_API_URL)) {
    problems.push(
      "NEXT_PUBLIC_API_URL must be set to a loopback URL without credentials, query or fragment",
    );
  }
  for (const name of Object.keys(env).sort()) {
    if (!isSet(env[name])) continue;
    if (CLERK_CREDENTIAL.test(name)) {
      problems.push(`${name} is set: unset Clerk keys for local mock runs`);
    } else if (name === "ELECTRON_EXTRA_LAUNCH_ARGS") {
      problems.push(`${name} is set: unset it for local mock runs`);
    } else if (BASE_URL_VARS.includes(name)) {
      if (!isLoopbackUrl(env[name])) {
        problems.push(
          `${name} must be a loopback URL without credentials, query or fragment`,
        );
      }
    } else if (
      name.toUpperCase().startsWith("CYPRESS_") &&
      !ALLOWED_CYPRESS_VARS.has(name)
    ) {
      problems.push(
        `${name} is set: Cypress overrides are not allowed in this run`,
      );
    }
  }
  return problems;
}

// Minimal KEY=VALUE reader for .env files; returns { key: value }.
export function parseEnvFile(text) {
  const out = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (line === "" || line.startsWith("#")) continue;
    const match = /^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(
      line,
    );
    if (!match) continue;
    let value = match[2].trim();
    if (
      value.length >= 2 &&
      (value[0] === '"' || value[0] === "'") &&
      value.at(-1) === value[0]
    ) {
      value = value.slice(1, -1);
    } else {
      value = value.replace(/\s+#.*$/, "");
    }
    out[match[1]] = value;
  }
  return out;
}

// Checks the frontend files `next dev` would load, plus cypress.env.json.
// Messages hold file and variable names only, never values.
export function checkFiles(dir = FRONTEND_DIR) {
  const problems = [];
  for (const file of NEXT_DEV_ENV_FILES) {
    const full = path.join(dir, file);
    if (!existsSync(full)) continue;
    const vars = parseEnvFile(readFileSync(full, "utf8"));
    for (const [name, value] of Object.entries(vars)) {
      if (!isSet(value)) continue;
      if (CLERK_CREDENTIAL.test(name)) {
        problems.push(
          `${file} sets ${name}: remove Clerk keys for local mock runs`,
        );
      } else if (name === "NEXT_PUBLIC_AUTH_MODE" && value !== "local") {
        problems.push(
          `${file} sets NEXT_PUBLIC_AUTH_MODE to a value other than local`,
        );
      } else if (
        name === "NEXT_PUBLIC_API_URL" &&
        value !== "auto" &&
        !isLoopbackUrl(value)
      ) {
        problems.push(`${file} sets NEXT_PUBLIC_API_URL to a non-loopback URL`);
      }
    }
  }
  if (existsSync(path.join(dir, "cypress.env.json"))) {
    problems.push(
      "cypress.env.json exists: Cypress overrides are not allowed in this run",
    );
  }
  return problems;
}

// Builds `cypress run` arguments. Throws on any argument outside the allowlist,
// so options such as --config, --env, --record or --key cannot be passed.
// Errors name the argument position, never its text.
export function buildCypressArgs(argv, env = {}) {
  const passthrough = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (BARE_FLAGS.has(arg)) {
      passthrough.push(arg);
    } else if (VALUE_FLAGS.has(arg)) {
      const value = argv[i + 1];
      if (value === undefined || value.startsWith("-")) {
        throw new Error(`${arg} needs a value`);
      }
      passthrough.push(arg, value);
      i += 1;
    } else {
      throw new Error(
        `argument ${i + 1} is not supported (allowed: --browser, --spec, --headed, --headless)`,
      );
    }
  }
  const baseUrl =
    env.CYPRESS_BASE_URL ?? env.CYPRESS_baseUrl ?? DEFAULT_BASE_URL;
  if (!isLoopbackUrl(baseUrl)) {
    throw new Error("the Cypress base URL must be a loopback URL");
  }
  return [
    "run",
    "--config",
    `forceHttp1=true,baseUrl=${baseUrl}`,
    ...passthrough,
  ];
}

// The cypress package does not export bin/cypress, so find it from package.json.
export function resolveCypressBin() {
  const require = createRequire(import.meta.url);
  const pkgPath = require.resolve("cypress/package.json");
  const { bin } = require(pkgPath);
  const rel = typeof bin === "string" ? bin : bin.cypress;
  return path.join(path.dirname(pkgPath), rel);
}

/**
 * @param {string[]} argv
 * @param {Record<string, string | undefined>} [env]
 * @param {{ log: (line: string) => void, error: (line: string) => void }} [out]
 * @param {string} [dir]
 */
export async function run(
  argv,
  env = process.env,
  out = console,
  dir = FRONTEND_DIR,
) {
  const problems = [...checkEnv(env), ...checkFiles(dir)];
  let args;
  try {
    args = buildCypressArgs(argv, env);
  } catch (error) {
    problems.push(error.message);
  }
  if (problems.length > 0) {
    for (const problem of problems) out.error(`e2e:local-http1: ${problem}`);
    return 1;
  }
  out.log(
    "e2e:local-http1: local mock run with forceHttp1=true (deprecated Cypress option, see cypress-io/cypress#35816)",
  );
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [resolveCypressBin(), ...args], {
      env,
      stdio: "inherit",
    });
    child.on("error", () => {
      out.error("e2e:local-http1: could not start Cypress");
      resolve(1);
    });
    child.on("exit", (code, signal) => resolve(signal ? 1 : (code ?? 1)));
  });
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  process.exitCode = await run(process.argv.slice(2));
}
