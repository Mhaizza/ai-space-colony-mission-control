// @vitest-environment node
import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

import { describe, expect, it } from "vitest";

import {
  DEFAULT_BASE_URL,
  buildCypressArgs,
  checkLocalOnly,
  isLoopbackUrl,
  resolveCypressBin,
  run,
} from "./e2e-local-http1.mjs";

const frontendDir = path.resolve(__dirname, "..");
const repoDir = path.resolve(frontendDir, "..");
const scriptPath = path.join(frontendDir, "scripts", "e2e-local-http1.mjs");

function quietOut() {
  const errors: string[] = [];
  const logs: string[] = [];
  return {
    errors,
    logs,
    out: {
      error: (line: string) => errors.push(line),
      log: (line: string) => logs.push(line),
    },
  };
}

describe("default path stays on Cypress defaults", () => {
  const pkg = JSON.parse(
    readFileSync(path.join(frontendDir, "package.json"), "utf8"),
  );

  it("keeps `npm run e2e` as plain cypress run", () => {
    expect(pkg.scripts.e2e).toBe("cypress run");
  });

  it("does not set forceHttp1 in cypress.config.ts", () => {
    const config = readFileSync(
      path.join(frontendDir, "cypress.config.ts"),
      "utf8",
    );
    expect(config).not.toMatch(/forceHttp1/);
  });

  it("does not use the opt-in script or forceHttp1 in CI", () => {
    const ci = readFileSync(
      path.join(repoDir, ".github", "workflows", "ci.yml"),
      "utf8",
    );
    expect(ci).not.toMatch(/e2e:local-http1|forceHttp1/);
  });

  it("exposes the opt-in script", () => {
    expect(pkg.scripts["e2e:local-http1"]).toBe(
      "node scripts/e2e-local-http1.mjs",
    );
  });

  it("has no #! line, so Vitest loads it on CRLF checkouts", () => {
    expect(readFileSync(scriptPath, "utf8").startsWith("#!")).toBe(false);
  });
});

describe("isLoopbackUrl", () => {
  it.each([
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://[::1]:3000",
    "https://localhost:8443",
  ])("accepts %s", (url) => {
    expect(isLoopbackUrl(url)).toBe(true);
  });

  it.each([
    "http://example.com",
    "http://localhost.example.com:3000",
    "http://192.168.1.5:3000",
    "http://user:pass@localhost:3000",
    "http://localhost:3000/a,forceHttp1=false",
    "ftp://localhost",
    "not a url",
  ])("rejects %s", (url) => {
    expect(isLoopbackUrl(url)).toBe(false);
  });
});

describe("checkLocalOnly", () => {
  it("allows a plain local environment", () => {
    expect(checkLocalOnly({})).toEqual([]);
    expect(
      checkLocalOnly({
        CI: "false",
        NEXT_PUBLIC_API_URL: "http://localhost:8000",
        NEXT_PUBLIC_AUTH_MODE: "local",
        CYPRESS_BASE_URL: "http://127.0.0.1:3000",
      }),
    ).toEqual([]);
  });

  it.each([{ CI: "true" }, { CI: "1" }, { GITHUB_ACTIONS: "true" }])(
    "refuses CI (%o)",
    (env) => {
      expect(checkLocalOnly(env).join()).toMatch(/CI is set/);
    },
  );

  it("refuses a non-loopback base URL", () => {
    expect(
      checkLocalOnly({ CYPRESS_BASE_URL: "https://staging.example.com" }),
    ).toHaveLength(1);
    expect(
      checkLocalOnly({ CYPRESS_baseUrl: "https://staging.example.com" }),
    ).toHaveLength(1);
  });

  it("refuses a non-loopback API URL", () => {
    expect(
      checkLocalOnly({ NEXT_PUBLIC_API_URL: "https://api.example.com" }),
    ).toHaveLength(1);
  });

  it("refuses an auth mode other than local", () => {
    expect(checkLocalOnly({ NEXT_PUBLIC_AUTH_MODE: "clerk" })).toHaveLength(1);
  });
});

describe("buildCypressArgs", () => {
  it("adds forceHttp1 and pins the loopback base URL", () => {
    expect(buildCypressArgs([])).toEqual([
      "run",
      "--config",
      `forceHttp1=true,baseUrl=${DEFAULT_BASE_URL}`,
    ]);
  });

  it("uses a loopback base URL from the environment", () => {
    expect(
      buildCypressArgs([], { CYPRESS_BASE_URL: "http://127.0.0.1:3100" })[2],
    ).toBe("forceHttp1=true,baseUrl=http://127.0.0.1:3100");
  });

  it("passes browser, spec and headed/headless through", () => {
    expect(
      buildCypressArgs([
        "--browser",
        "chrome",
        "--spec",
        "cypress/e2e/a.cy.ts,cypress/e2e/b.cy.ts",
        "--headless",
      ]).slice(3),
    ).toEqual([
      "--browser",
      "chrome",
      "--spec",
      "cypress/e2e/a.cy.ts,cypress/e2e/b.cy.ts",
      "--headless",
    ]);
  });

  it.each([
    ["--config", "forceHttp1=false"],
    ["--config-file", "other.config.ts"],
    ["--env", "x=1"],
    ["--record"],
    ["--key", "abc"],
    ["--browser=chrome"],
    ["cypress/e2e/a.cy.ts"],
  ])("rejects %s", (...argv) => {
    expect(() => buildCypressArgs(argv)).toThrow(/unsupported argument/);
  });

  it("rejects a flag with no value", () => {
    expect(() => buildCypressArgs(["--spec"])).toThrow(/needs a value/);
    expect(() => buildCypressArgs(["--browser", "--headed"])).toThrow(
      /needs a value/,
    );
  });
});

describe("resolveCypressBin", () => {
  it("finds the installed cypress command-line entry", () => {
    const bin = resolveCypressBin();
    expect(path.basename(bin)).toBe("cypress");
    expect(existsSync(bin)).toBe(true);
  });
});

describe("run", () => {
  it("refuses in CI before starting Cypress", async () => {
    const q = quietOut();
    expect(await run([], { CI: "true" }, q.out)).toBe(1);
    expect(q.errors.join()).toMatch(/CI is set/);
    expect(q.logs).toEqual([]);
  });

  it("refuses an unsupported argument before starting Cypress", async () => {
    const q = quietOut();
    expect(await run(["--record"], {}, q.out)).toBe(1);
    expect(q.errors.join()).toMatch(/unsupported argument/);
    expect(q.logs).toEqual([]);
  });

  it("exits 1 from the command line in CI", async () => {
    const result = await promisify(execFile)(process.execPath, [scriptPath], {
      env: { ...process.env, CI: "true" },
    }).catch((error: { code: number; stderr: string }) => error);
    expect(result).toMatchObject({ code: 1 });
    expect((result as { stderr: string }).stderr).toMatch(/CI is set/);
  });
});
