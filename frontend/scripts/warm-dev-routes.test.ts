// @vitest-environment node
import { execFile } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import http from "node:http";
import net, { type AddressInfo } from "node:net";
import path from "node:path";
import { promisify } from "node:util";

import { afterEach, describe, expect, it } from "vitest";

import {
  E2E_ROUTES,
  connectHost,
  findAssets,
  parseArgs,
  run,
  sameOriginUrl,
  waitForServer,
  warmRoute,
} from "./warm-dev-routes.mjs";

const frontendDir = path.resolve(__dirname, "..");
const scriptPath = path.join(frontendDir, "scripts", "warm-dev-routes.mjs");

function cypressSources(): { file: string; source: string }[] {
  const dirs = ["cypress/e2e", "cypress/support"];
  return dirs.flatMap((dir) =>
    readdirSync(path.join(frontendDir, dir))
      .filter((name) => /\.[jt]sx?$/.test(name))
      .map((name) => ({
        file: `${dir}/${name}`,
        source: readFileSync(path.join(frontendDir, dir, name), "utf8"),
      })),
  );
}

describe("E2E_ROUTES", () => {
  const sources = cypressSources();
  const visited = new Map<string, string>();
  const nonLiteral: string[] = [];
  for (const { file, source } of sources) {
    // A spec may name its path once, as `const fooUrl = "/path?query"`.
    const constants = new Map(
      [...source.matchAll(/const (\w+) = ["'`]([^"'`$]+)["'`];/g)].map((m) => [
        m[1],
        m[2],
      ]),
    );
    for (const match of source.matchAll(/cy\.visit\(\s*([^,)\s]+)/g)) {
      const named = constants.get(match[1]);
      const literal = named
        ? [match[1], named]
        : /^["'`]([^"'`$]+)["'`]$/.exec(match[1]);
      if (!literal) {
        nonLiteral.push(`${file}: cy.visit(${match[1]}`);
        continue;
      }
      visited.set(literal[1].split(/[?#]/)[0], file);
    }
  }

  it("finds the suite's cy.visit calls", () => {
    expect(visited.size).toBeGreaterThan(0);
  });

  it("only sees literal paths, so no visited route can be missed", () => {
    expect(nonLiteral).toEqual([]);
  });

  it("warms every route a spec visits", () => {
    const missing = [...visited.keys()]
      .filter((route) => !E2E_ROUTES.includes(route))
      .map((route) => `${route} (${visited.get(route)})`);
    expect(missing).toEqual([]);
  });

  it("lists no route the suite no longer visits", () => {
    expect(E2E_ROUTES.filter((route) => !visited.has(route))).toEqual([]);
  });
});

describe("parseArgs", () => {
  it("defaults to the suite routes and Cypress base URL", () => {
    expect(parseArgs([], {})).toMatchObject({
      baseUrl: "http://localhost:3000",
      routes: E2E_ROUTES,
      json: false,
    });
    expect(
      parseArgs([], { CYPRESS_BASE_URL: "http://127.0.0.1:4000" }).baseUrl,
    ).toBe("http://127.0.0.1:4000");
  });

  it("rejects unknown flags and bad numbers", () => {
    expect(() => parseArgs(["--nope"], {})).toThrow(
      "argument 1 is not supported",
    );
    expect(() => parseArgs(["--route-timeout-ms", "0"], {})).toThrow(
      "positive",
    );
    expect(() => parseArgs(["--route"], {})).toThrow(
      "Missing value for --route",
    );
  });

  it.each([
    "https://example.com",
    "http://192.168.1.5:3000",
    "http://user:fake-pass-1234@localhost:3000",
    "http://localhost:3000/?token=fake-token-5678",
  ])("refuses a non-loopback or credential-bearing base URL (%s)", (url) => {
    for (const parse of [
      () => parseArgs(["--base-url", url], {}),
      () => parseArgs([], { CYPRESS_BASE_URL: url }),
    ]) {
      expect(parse).toThrow(/^the base URL must be a loopback URL/);
      try {
        parse();
      } catch (error) {
        expect((error as Error).message).not.toMatch(/fake-|example|192/);
      }
    }
  });

  it.each([
    "//example.com/x",
    "https://example.com/x",
    "x",
    "/\\x",
    "/\t/example.invalid/x",
    "/\n/example.invalid/x",
    "/\r/example.invalid/x",
    "/ /example.invalid/x",
    "/\u0000x",
  ])("refuses a route that is not a path on the dev server (%s)", (route) => {
    expect(() => parseArgs(["--route", route], {})).toThrow(
      "route 1 must be a path that starts with /",
    );
  });

  it("does not print an unsupported argument", () => {
    expect(() => parseArgs(["--key=fake-token-5678"], {})).toThrow(
      /^argument 1 is not supported$/,
    );
  });
});

it("has no #! line, so Vitest still loads it from a CRLF checkout", () => {
  // Vite's SSR transform only skips a "#!...\n" line. On a Windows checkout
  // with CRLF the line ends "\r\n", imports get hoisted above it and the
  // file fails with a SyntaxError. The script always runs as `node <file>`.
  expect(readFileSync(scriptPath, "utf8").startsWith("#!")).toBe(false);
});

it("findAssets picks /_next files once and unescapes &amp;", () => {
  const html =
    '<script src="/_next/a.js"></script><link href="/_next/b.css?v=1&amp;x=2">' +
    '<script src="/_next/a.js"></script><img src="/logo.png">';
  expect(findAssets(html)).toEqual(["/_next/a.js", "/_next/b.css?v=1&x=2"]);
});

type Handler = (req: http.IncomingMessage, res: http.ServerResponse) => void;
const servers: http.Server[] = [];

async function serve(handler: Handler): Promise<string> {
  const server = http.createServer(handler);
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
}

afterEach(async () => {
  await Promise.all(
    servers.splice(0).map(
      (server) =>
        new Promise((resolve) => {
          server.closeAllConnections();
          server.close(resolve);
        }),
    ),
  );
});

const page =
  '<html><script src="/_next/app.js"></script><link href="/_next/app.css"></html>';
const fakeNext: Handler = (req, res) => {
  if (req.url === "/ok" || req.url === "/also-ok") {
    res.end(page);
  } else if (req.url === "/bad-asset") {
    res.end('<script src="/_next/missing.js"></script>');
  } else if (req.url === "/hang") {
    // never answers
  } else if (req.url?.startsWith("/_next/app.")) {
    res.end("x");
  } else {
    res.statusCode = 404;
    res.end("not found");
  }
};

function capture() {
  const lines = { log: [] as string[], error: [] as string[] };
  const out = {
    log: (line: string) => lines.log.push(line),
    error: (line: string) => lines.error.push(line),
  };
  return { lines, out };
}

describe("warmRoute", () => {
  it("loads the page and its assets with timings", async () => {
    const baseUrl = await serve(fakeNext);
    const result = await warmRoute(baseUrl, "/ok", 5_000);
    expect(result).toMatchObject({
      route: "/ok",
      ok: true,
      status: 200,
      assets: 2,
      error: null,
    });
    expect(result.totalMs).toBeGreaterThanOrEqual(result.htmlMs ?? 0);
  });

  it("fails a route that is not 200", async () => {
    const baseUrl = await serve(fakeNext);
    expect(await warmRoute(baseUrl, "/gone", 5_000)).toMatchObject({
      ok: false,
      status: 404,
      error: "HTTP 404",
    });
  });

  it("fails a page whose asset is missing, naming the asset", async () => {
    const baseUrl = await serve(fakeNext);
    expect(await warmRoute(baseUrl, "/bad-asset", 5_000)).toMatchObject({
      ok: false,
      error: "asset failed: /_next/missing.js HTTP 404",
    });
  });

  it("fails a route that does not answer in time", async () => {
    const baseUrl = await serve(fakeNext);
    expect(await warmRoute(baseUrl, "/hang", 200)).toMatchObject({
      ok: false,
      error: "timed out after 200ms",
    });
  });
});

describe("run", () => {
  it("returns 0 and prints every route when all warm", async () => {
    const baseUrl = await serve(fakeNext);
    const { lines, out } = capture();
    const code = await run(
      ["--base-url", baseUrl, "--route", "/ok", "--route", "/also-ok"],
      {},
      out,
    );
    expect(code).toBe(0);
    expect(lines.log.filter((line) => line.startsWith("ok "))).toHaveLength(2);
    expect(lines.log.at(-1)).toMatch(/^warm-up: 2\/2 routes in /);
    expect(lines.error).toEqual([]);
  });

  it("returns 1 and names every failed route, after trying the rest", async () => {
    const baseUrl = await serve(fakeNext);
    const { lines, out } = capture();
    const code = await run(
      [
        "--base-url",
        baseUrl,
        "--route",
        "/gone",
        "--route",
        "/ok",
        "--route",
        "/hang",
        "--route-timeout-ms",
        "200",
      ],
      {},
      out,
    );
    expect(code).toBe(1);
    expect(lines.log.some((line) => line.startsWith("ok   /ok"))).toBe(true);
    expect(lines.error).toContain("warm-up failed for: /gone, /hang");
    expect(
      lines.error.some(
        (line) =>
          line.includes("FAIL /hang") && line.includes("timed out after 200ms"),
      ),
    ).toBe(true);
  });

  it("returns 1 when the dev server is not running", async () => {
    const baseUrl = await serve(fakeNext);
    const server = servers.pop() as http.Server;
    await new Promise((resolve) => server.close(resolve));
    const { lines, out } = capture();
    const code = await run(
      ["--base-url", baseUrl, "--wait-for-server-ms", "300"],
      {},
      out,
    );
    expect(code).toBe(1);
    expect(lines.error[0]).toMatch(/did not accept connections within 300ms/);
  });

  it("prints JSON timings with --json", async () => {
    const baseUrl = await serve(fakeNext);
    const { lines, out } = capture();
    expect(
      await run(["--base-url", baseUrl, "--route", "/ok", "--json"], {}, out),
    ).toBe(0);
    const report = JSON.parse(lines.log.join("\n"));
    expect(report.results[0]).toMatchObject({ route: "/ok", ok: true });
    expect(typeof report.totalMs).toBe("number");
  });
});

it("the CLI exits 1 when a route fails", async () => {
  const baseUrl = await serve(fakeNext);
  const exec = promisify(execFile);
  await expect(
    exec(process.execPath, [
      scriptPath,
      "--base-url",
      baseUrl,
      "--route",
      "/gone",
    ]),
  ).rejects.toMatchObject({
    code: 1,
    stderr: expect.stringContaining("warm-up failed for: /gone"),
  });
  const { stdout } = await exec(process.execPath, [
    scriptPath,
    "--base-url",
    baseUrl,
    "--route",
    "/ok",
  ]);
  expect(stdout).toContain("warm-up: 1/1 routes");
});

describe("sameOriginUrl", () => {
  const base = "http://127.0.0.1:3000";

  it.each(["/", "/boards/b1", "/skills/marketplace?tab=all", "/_next/a.js"])(
    "keeps %s on the dev server",
    (pathname) => {
      expect(sameOriginUrl(pathname, base)?.origin).toBe(base);
    },
  );

  it.each([
    "/\t/example.invalid/x",
    "/\n/example.invalid/x",
    "/\r/example.invalid/x",
    "/\t\n/example.invalid/x",
    "//example.invalid/x",
    "/\\example.invalid/x",
    "/\u007f/example.invalid/x",
    "http://example.invalid/x",
    "x",
  ])("refuses a path that could leave the dev server (%j)", (pathname) => {
    expect(sameOriginUrl(pathname, base)).toBeNull();
  });

  it("refuses the probe that URL parsing would send to another host", () => {
    const probe = "/\t/example.invalid/x";
    // Plain URL parsing drops the tab and resolves to another origin.
    expect(new URL(probe, base).origin).toBe("http://example.invalid");
    expect(sameOriginUrl(probe, base)).toBeNull();
  });
});

describe("redirects are never followed", () => {
  it("fails a route that redirects, without contacting the target", async () => {
    let outsideHits = 0;
    const outside = await serve((_req, res) => {
      outsideHits += 1;
      res.end(page);
    });
    const base = await serve((_req, res) => {
      res.writeHead(302, { Location: `${outside}/x` });
      res.end();
    });
    const result = await warmRoute(base, "/", 5_000);
    expect(result.ok).toBe(false);
    expect(result.status).toBe(302);
    expect(result.error).toBe("HTTP 302 redirect, not followed");
    expect(outsideHits).toBe(0);
  });

  it("fails an asset that redirects, without contacting the target", async () => {
    let outsideHits = 0;
    const outside = await serve((_req, res) => {
      outsideHits += 1;
      res.end("x");
    });
    const base = await serve((req, res) => {
      if (req.url === "/") return res.end(page);
      res.writeHead(307, { Location: `${outside}${req.url}` });
      res.end();
    });
    const result = await warmRoute(base, "/", 5_000);
    expect(result.ok).toBe(false);
    expect(result.error).toBe(
      "asset failed: /_next/app.css HTTP 307 redirect, not followed, /_next/app.js HTTP 307 redirect, not followed",
    );
    expect(outsideHits).toBe(0);
  });

  it("refuses a route that would leave the dev server, before any request", async () => {
    let hits = 0;
    const base = await serve((_req, res) => {
      hits += 1;
      res.end(page);
    });
    const result = await warmRoute(base, "/\t/example.invalid/x", 5_000);
    expect(result).toMatchObject({
      ok: false,
      error: "route is not a path on the dev server",
    });
    expect(hits).toBe(0);
  });
});

describe("IPv6 loopback", () => {
  it("connects to a bare ::1, not the bracketed URL hostname", () => {
    expect(connectHost(new URL("http://[::1]:3000"))).toBe("::1");
    expect(connectHost(new URL("http://127.0.0.1:3000"))).toBe("127.0.0.1");
    expect(connectHost(new URL("http://localhost:3000"))).toBe("localhost");
  });

  function hasIpv6Loopback(): Promise<boolean> {
    return new Promise((resolve) => {
      const probe = net.createServer();
      probe.once("error", () => resolve(false));
      probe.listen(0, "::1", () => probe.close(() => resolve(true)));
    });
  }

  it("waits for a dev server on [::1] (skipped where IPv6 loopback is off)", async (ctx) => {
    if (!(await hasIpv6Loopback())) ctx.skip();
    const server = net.createServer();
    await new Promise<void>((resolve) => server.listen(0, "::1", resolve));
    const { port } = server.address() as AddressInfo;
    try {
      await expect(
        waitForServer(`http://[::1]:${port}`, 2_000, 50),
      ).resolves.toBeUndefined();
    } finally {
      await new Promise((resolve) => server.close(resolve));
    }
  });
});
