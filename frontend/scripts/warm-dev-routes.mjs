// Warm up `next dev` before Cypress runs.
//
// `next dev` compiles each route the first time it is requested. Without a
// warm-up that first compile happens inside a spec, so a slow machine fails a
// page-load timeout instead of a real assertion. This script requests every
// route the E2E suite visits, plus the JS/CSS each page loads, and prints how
// long each one took. It exits 1, naming the route, if any route or asset
// fails, so a broken warm-up is reported instead of hidden.
//
// It only talks to a loopback dev server (localhost, 127.0.0.1 or [::1]): every
// route and asset must resolve to that exact origin, and redirects are never
// followed. Errors name the argument position, not its text.
// Warming does not fix the separate Cypress native-network stall
// (cypress-io/cypress#35816); see `npm run e2e:local-http1` for that.
//
// Usage: node scripts/warm-dev-routes.mjs [--base-url URL] [--route /path]...
//        [--route-timeout-ms N] [--wait-for-server-ms N] [--json]

import net from "node:net";
import { pathToFileURL } from "node:url";

import { isLoopbackUrl } from "./e2e-local-http1.mjs";

// Every path the Cypress suite passes to cy.visit(). A unit test keeps this
// list in step with cypress/e2e and cypress/support.
export const E2E_ROUTES = [
  "/",
  "/activity",
  "/approvals",
  "/boards",
  "/boards/b1",
  "/dashboard",
  "/mission",
  "/onboarding",
  "/organization",
  "/skills/marketplace",
  "/skills/packs",
];

export const DEFAULTS = {
  baseUrl: "http://localhost:3000",
  routeTimeoutMs: 300_000,
  waitForServerMs: 120_000,
};

/**
 * @param {string[]} argv
 * @param {Record<string, string | undefined>} [env]
 */
export function parseArgs(argv, env = {}) {
  const options = {
    baseUrl: env.CYPRESS_BASE_URL || DEFAULTS.baseUrl,
    routes: [],
    routeTimeoutMs: DEFAULTS.routeTimeoutMs,
    waitForServerMs: DEFAULTS.waitForServerMs,
    json: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      const value = argv[i + 1];
      if (value === undefined) throw new Error(`Missing value for ${arg}`);
      i += 1;
      return value;
    };
    if (arg === "--base-url") options.baseUrl = next();
    else if (arg === "--route") options.routes.push(next());
    else if (arg === "--route-timeout-ms")
      options.routeTimeoutMs = toMs(arg, next());
    else if (arg === "--wait-for-server-ms")
      options.waitForServerMs = toMs(arg, next());
    else if (arg === "--json") options.json = true;
    else throw new Error(`argument ${i + 1} is not supported`);
  }
  if (!isLoopbackUrl(options.baseUrl)) {
    throw new Error(
      "the base URL must be a loopback URL without credentials, query or fragment",
    );
  }
  options.routes.forEach((route, index) => {
    if (sameOriginUrl(route, options.baseUrl) === null) {
      throw new Error(`route ${index + 1} must be a path that starts with /`);
    }
  });
  if (options.routes.length === 0) options.routes = [...E2E_ROUTES];
  return options;
}

// ASCII control characters, space and backslash. URL parsing drops or rewrites
// these, so "/<TAB>/host/x" would otherwise resolve to another host.
const UNSAFE_PATH_CHARS = /[\u0000-\u0020\u007f\\]/;

// Resolves a path against the dev server. Returns the URL only when it is a
// plain "/..." path that stays on exactly the same origin; otherwise null.
export function sameOriginUrl(pathname, baseUrl) {
  if (
    typeof pathname !== "string" ||
    !pathname.startsWith("/") ||
    pathname.startsWith("//") ||
    UNSAFE_PATH_CHARS.test(pathname)
  ) {
    return null;
  }
  let url;
  try {
    url = new URL(pathname, baseUrl);
  } catch {
    return null;
  }
  if (
    url.origin !== new URL(baseUrl).origin ||
    url.username !== "" ||
    url.password !== ""
  ) {
    return null;
  }
  return url;
}

// net.connect wants a bare IPv6 address, but URL.hostname keeps the brackets.
export function connectHost(url) {
  return url.hostname.replace(/^\[(.*)\]$/, "$1");
}

function toMs(flag, value) {
  const ms = Number(value);
  if (!Number.isInteger(ms) || ms <= 0) {
    throw new Error(`${flag} must be a positive whole number of milliseconds`);
  }
  return ms;
}

function canConnect(host, port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port });
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("error", () => resolve(false));
  });
}

// Waits until the dev server accepts connections. It does not request a page,
// so it never triggers a compile of its own.
export async function waitForServer(baseUrl, timeoutMs, pollMs = 500) {
  const url = new URL(baseUrl);
  const port = Number(url.port || (url.protocol === "https:" ? 443 : 80));
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    if (await canConnect(connectHost(url), port)) return;
    if (Date.now() >= deadline) {
      throw new Error(
        `Dev server at ${url.origin} did not accept connections within ${timeoutMs}ms. Is \`npm run dev\` running?`,
      );
    }
    await new Promise((resolve) => setTimeout(resolve, pollMs));
  }
}

export function findAssets(html) {
  const assets = new Set();
  for (const match of html.matchAll(/(?:src|href)="(\/_next\/[^"]+)"/g)) {
    assets.add(match[1].replace(/&amp;/g, "&"));
  }
  return [...assets];
}

function describeError(error, timeoutMs) {
  if (error?.name === "TimeoutError" || error?.name === "AbortError") {
    return `timed out after ${timeoutMs}ms`;
  }
  const cause = error?.cause?.code || error?.cause?.message;
  return cause
    ? `${error.message} (${cause})`
    : String(error?.message || error);
}

// html phase = Next compiles the route (server and client) and renders it.
// assets phase = the browser-side JS/CSS the page loads, which Cypress waits
// for before the page's load event.
export async function warmRoute(baseUrl, route, timeoutMs) {
  const signal = AbortSignal.timeout(timeoutMs);
  const started = performance.now();
  const result = {
    route,
    ok: false,
    status: null,
    htmlMs: null,
    assetsMs: null,
    totalMs: null,
    assets: 0,
    error: null,
  };
  try {
    const routeUrl = sameOriginUrl(route, baseUrl);
    if (routeUrl === null) {
      result.error = "route is not a path on the dev server";
      return result;
    }
    // Never follow a redirect: it could leave the dev server.
    const response = await fetch(routeUrl, { signal, redirect: "manual" });
    const html = await response.text();
    result.status = response.status;
    result.htmlMs = Math.round(performance.now() - started);
    if (response.status >= 300 && response.status < 400) {
      result.error = `HTTP ${response.status} redirect, not followed`;
      return result;
    }
    if (response.status !== 200) {
      result.error = `HTTP ${response.status}`;
      return result;
    }
    const assets = findAssets(html);
    if (assets.some((asset) => sameOriginUrl(asset, baseUrl) === null)) {
      result.error = "a page asset link does not stay on the dev server";
      return result;
    }
    result.assets = assets.length;
    const assetsStarted = performance.now();
    const failures = [];
    await Promise.all(
      assets.map(async (asset) => {
        const assetResponse = await fetch(sameOriginUrl(asset, baseUrl), {
          signal,
          redirect: "manual",
        });
        await assetResponse.arrayBuffer();
        if (assetResponse.status >= 300 && assetResponse.status < 400) {
          failures.push(
            `${asset} HTTP ${assetResponse.status} redirect, not followed`,
          );
        } else if (assetResponse.status !== 200) {
          failures.push(`${asset} HTTP ${assetResponse.status}`);
        }
      }),
    );
    result.assetsMs = Math.round(performance.now() - assetsStarted);
    if (failures.length > 0) {
      result.error = `asset failed: ${failures.sort().join(", ")}`;
      return result;
    }
    result.ok = true;
    return result;
  } catch (error) {
    result.error = describeError(error, timeoutMs);
    return result;
  } finally {
    result.totalMs = Math.round(performance.now() - started);
  }
}

const seconds = (ms) => (ms === null ? "-" : `${(ms / 1000).toFixed(2)}s`);

export function formatResult(result) {
  const timings = `html ${seconds(result.htmlMs)}, assets ${seconds(result.assetsMs)}, total ${seconds(result.totalMs)}`;
  return result.ok
    ? `ok   ${result.route}  ${timings} (${result.assets} assets)`
    : `FAIL ${result.route}  ${timings}: ${result.error}`;
}

/**
 * Returns the process exit code: 0 when every route warmed, 1 otherwise.
 * @param {string[]} argv
 * @param {Record<string, string | undefined>} [env]
 * @param {{ log: (line: string) => void; error: (line: string) => void }} [out]
 */
export async function run(argv, env = process.env, out = console) {
  let options;
  try {
    options = parseArgs(argv, env);
  } catch (error) {
    out.error(`warm-up: ${error.message}`);
    return 1;
  }
  try {
    await waitForServer(options.baseUrl, options.waitForServerMs);
  } catch (error) {
    out.error(`warm-up failed: ${error.message}`);
    return 1;
  }
  const started = performance.now();
  const results = [];
  for (const route of options.routes) {
    const result = await warmRoute(
      options.baseUrl,
      route,
      options.routeTimeoutMs,
    );
    results.push(result);
    if (options.json) continue;
    if (result.ok) out.log(formatResult(result));
    else out.error(formatResult(result));
  }
  const totalMs = Math.round(performance.now() - started);
  const failed = results.filter((result) => !result.ok);
  if (options.json) {
    out.log(
      JSON.stringify({ baseUrl: options.baseUrl, totalMs, results }, null, 2),
    );
  } else {
    out.log(
      `warm-up: ${results.length - failed.length}/${results.length} routes in ${seconds(totalMs)}`,
    );
  }
  if (failed.length > 0) {
    out.error(
      `warm-up failed for: ${failed.map((result) => result.route).join(", ")}`,
    );
    return 1;
  }
  return 0;
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  process.exitCode = await run(process.argv.slice(2));
}
