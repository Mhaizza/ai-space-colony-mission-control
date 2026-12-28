// Opt-in, local-only Cypress run with `forceHttp1: true`.
//
// Why: on Cypress 16.5.1 with Chrome, the native network path (CDP Fetch
// response interception) sometimes never releases a script body, so the page
// never fires `load` and `cy.visit()` times out (upstream cypress-io/cypress
// #35816; similar #34969). `forceHttp1: true` makes Cypress use its older
// proxy network path instead, which avoided the stall in local mock runs.
//
// Limits, on purpose:
// - Only for the local mock E2E stack on a loopback address. It refuses to run
//   in CI, against a non-loopback base URL or API URL, or with a non-local auth
//   mode, and it accepts only --browser, --spec, --headed and --headless.
// - `npm run e2e` and CI keep Cypress defaults (native network path). This
//   script does not change cypress.config.ts, timeouts, retries or assertions.
// - `forceHttp1` is deprecated in Cypress 16. Remove this script once a Cypress
//   release fixes #35816 and `npm run e2e` runs clean locally without it.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";

export const DEFAULT_BASE_URL = "http://localhost:3000";
const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const VALUE_FLAGS = new Set(["--browser", "-b", "--spec", "-s"]);
const BARE_FLAGS = new Set(["--headed", "--headless"]);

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
    url.password === ""
  );
}

function isTruthy(value) {
  return (
    value !== undefined && value !== "" && value !== "0" && value !== "false"
  );
}

// Returns the reasons this run must not use forceHttp1; empty means allowed.
export function checkLocalOnly(env) {
  const problems = [];
  if (isTruthy(env.CI) || isTruthy(env.GITHUB_ACTIONS)) {
    problems.push(
      "CI is set: CI keeps Cypress defaults, use `npm run e2e` there",
    );
  }
  const baseUrl = env.CYPRESS_BASE_URL ?? env.CYPRESS_baseUrl;
  if (baseUrl !== undefined && !isLoopbackUrl(baseUrl)) {
    problems.push(`base URL ${baseUrl} is not a loopback address`);
  }
  if (
    env.NEXT_PUBLIC_API_URL !== undefined &&
    !isLoopbackUrl(env.NEXT_PUBLIC_API_URL)
  ) {
    problems.push(
      `NEXT_PUBLIC_API_URL ${env.NEXT_PUBLIC_API_URL} is not a loopback address`,
    );
  }
  if (
    env.NEXT_PUBLIC_AUTH_MODE !== undefined &&
    env.NEXT_PUBLIC_AUTH_MODE !== "local"
  ) {
    problems.push(
      `NEXT_PUBLIC_AUTH_MODE ${env.NEXT_PUBLIC_AUTH_MODE} is not "local"`,
    );
  }
  return problems;
}

// Builds `cypress run` arguments. Throws on any argument outside the allowlist,
// so options such as --config, --env, --record or --key cannot be passed.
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
        `unsupported argument ${arg} (allowed: --browser, --spec, --headed, --headless)`,
      );
    }
  }
  const baseUrl =
    env.CYPRESS_BASE_URL ?? env.CYPRESS_baseUrl ?? DEFAULT_BASE_URL;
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
 */
export async function run(argv, env = process.env, out = console) {
  const problems = checkLocalOnly(env);
  if (problems.length > 0) {
    for (const problem of problems) out.error(`e2e:local-http1: ${problem}`);
    return 1;
  }
  let args;
  try {
    args = buildCypressArgs(argv, env);
  } catch (error) {
    out.error(`e2e:local-http1: ${error.message}`);
    return 1;
  }
  out.log(
    "e2e:local-http1: local mock run with forceHttp1=true (deprecated Cypress option, see cypress-io/cypress#35816)",
  );
  const cypressBin = resolveCypressBin();
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [cypressBin, ...args], {
      env,
      stdio: "inherit",
    });
    child.on("error", (error) => {
      out.error(`e2e:local-http1: ${error.message}`);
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
