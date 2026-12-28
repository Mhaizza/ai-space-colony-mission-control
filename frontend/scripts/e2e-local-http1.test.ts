// @vitest-environment node
import { execFile } from "node:child_process";
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { promisify } from "node:util";

import { afterEach, describe, expect, it } from "vitest";

import {
  DEFAULT_BASE_URL,
  buildCypressArgs,
  checkEnv,
  checkFiles,
  isLoopbackUrl,
  parseEnvFile,
  resolveCypressBin,
  run,
} from "./e2e-local-http1.mjs";

const frontendDir = path.resolve(__dirname, "..");
const repoDir = path.resolve(frontendDir, "..");
const scriptPath = path.join(frontendDir, "scripts", "e2e-local-http1.mjs");

// The exact environment the opt-in needs.
const LOCAL = {
  NEXT_PUBLIC_AUTH_MODE: "local",
  NEXT_PUBLIC_API_URL: "http://localhost:8000",
};
// Synthetic values only; tests check that none of them is ever printed.
const FAKE_PASSWORD = "fake-pass-1234";
const FAKE_KEY = "pk_test_ZmFrZS1rZXktZm9yLXRlc3RzLm9ubHk";
const FAKE_TOKEN = "fake-record-token-5678";

const tempDirs: string[] = [];
function tempDir(files: Record<string, string> = {}): string {
  const dir = mkdtempSync(path.join(tmpdir(), "e2e-local-http1-"));
  tempDirs.push(dir);
  for (const [name, text] of Object.entries(files)) {
    writeFileSync(path.join(dir, name), text);
  }
  return dir;
}
afterEach(() => {
  while (tempDirs.length > 0) {
    rmSync(tempDirs.pop() as string, { recursive: true, force: true });
  }
});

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
    `http://user:${FAKE_PASSWORD}@localhost:3000`,
    "http://localhost:3000/?token=x",
    "http://localhost:3000/#x",
    "http://localhost:3000/a,forceHttp1=false",
    "ftp://localhost",
    "auto",
    "not a url",
  ])("rejects %s", (url) => {
    expect(isLoopbackUrl(url)).toBe(false);
  });

  it("rejects a missing value", () => {
    expect(isLoopbackUrl(undefined)).toBe(false);
  });
});

describe("checkEnv", () => {
  it("allows exactly the local mock environment", () => {
    expect(checkEnv(LOCAL)).toEqual([]);
    expect(
      checkEnv({
        ...LOCAL,
        CI: "false",
        PATH: "/usr/bin",
        CYPRESS_CACHE_FOLDER: "/cache",
        CYPRESS_RUN_BINARY: "/cache/Cypress",
        CYPRESS_BASE_URL: "http://127.0.0.1:3000",
        NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY: "",
      }),
    ).toEqual([]);
  });

  it("requires NEXT_PUBLIC_AUTH_MODE=local", () => {
    expect(
      checkEnv({ NEXT_PUBLIC_API_URL: LOCAL.NEXT_PUBLIC_API_URL }),
    ).toEqual(["NEXT_PUBLIC_AUTH_MODE must be set to local"]);
    expect(checkEnv({ ...LOCAL, NEXT_PUBLIC_AUTH_MODE: "clerk" })).toEqual([
      "NEXT_PUBLIC_AUTH_MODE must be set to local",
    ]);
  });

  it.each([undefined, "", "auto", "https://api.example.com"])(
    "requires a loopback NEXT_PUBLIC_API_URL (%s)",
    (value) => {
      expect(checkEnv({ ...LOCAL, NEXT_PUBLIC_API_URL: value }).join()).toMatch(
        /^NEXT_PUBLIC_API_URL must be set to a loopback URL/,
      );
    },
  );

  it.each([{ CI: "true" }, { CI: "1" }, { GITHUB_ACTIONS: "true" }])(
    "refuses CI (%o)",
    (env) => {
      expect(checkEnv({ ...LOCAL, ...env }).join()).toMatch(
        /CI or GITHUB_ACTIONS is set/,
      );
    },
  );

  it.each([
    "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY",
    "CLERK_SECRET_KEY",
    "CLERK_API_TOKEN",
  ])("refuses an inherited Clerk credential %s", (name) => {
    expect(checkEnv({ ...LOCAL, [name]: FAKE_KEY })).toEqual([
      `${name} is set: unset Clerk keys for local mock runs`,
    ]);
  });

  it.each([
    "CYPRESS_RECORD_KEY",
    "CYPRESS_PROJECT_ID",
    "CYPRESS_defaultCommandTimeout",
    "CYPRESS_retries",
    "CYPRESS_CONFIG_FILE",
  ])("refuses the Cypress override %s", (name) => {
    expect(checkEnv({ ...LOCAL, [name]: FAKE_TOKEN })).toEqual([
      `${name} is set: Cypress overrides are not allowed in this run`,
    ]);
  });

  it("refuses ELECTRON_EXTRA_LAUNCH_ARGS", () => {
    expect(
      checkEnv({ ...LOCAL, ELECTRON_EXTRA_LAUNCH_ARGS: "--x" }),
    ).toHaveLength(1);
  });

  it.each(["CYPRESS_BASE_URL", "CYPRESS_baseUrl"])(
    "refuses a non-loopback %s",
    (name) => {
      expect(
        checkEnv({ ...LOCAL, [name]: "https://staging.example.com" }),
      ).toEqual([
        `${name} must be a loopback URL without credentials, query or fragment`,
      ]);
    },
  );

  it("never prints a rejected value", () => {
    const problems = checkEnv({
      NEXT_PUBLIC_AUTH_MODE: `x${FAKE_TOKEN}`,
      NEXT_PUBLIC_API_URL: `http://user:${FAKE_PASSWORD}@localhost:8000/?k=${FAKE_TOKEN}`,
      CYPRESS_BASE_URL: `http://user:${FAKE_PASSWORD}@localhost:3000`,
      NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY: FAKE_KEY,
      CYPRESS_RECORD_KEY: FAKE_TOKEN,
    }).join("\n");
    expect(problems).not.toBe("");
    for (const secret of [FAKE_PASSWORD, FAKE_KEY, FAKE_TOKEN]) {
      expect(problems).not.toContain(secret);
    }
  });
});

describe("parseEnvFile", () => {
  it("reads plain, quoted, exported and commented lines", () => {
    expect(
      parseEnvFile(
        [
          "# comment",
          "A=1",
          'B="two words"',
          "export C='3'",
          "D=4 # trailing",
          "E=",
          "not a line",
        ].join("\r\n"),
      ),
    ).toEqual({ A: "1", B: "two words", C: "3", D: "4", E: "" });
  });
});

describe("checkFiles", () => {
  it("allows no env files", () => {
    expect(checkFiles(tempDir())).toEqual([]);
  });

  it("allows a copy of .env.example", () => {
    const example = readFileSync(
      path.join(frontendDir, ".env.example"),
      "utf8",
    );
    expect(checkFiles(tempDir({ ".env.local": example }))).toEqual([]);
  });

  it.each([".env", ".env.development", ".env.local", ".env.development.local"])(
    "refuses a Clerk key in %s without printing it",
    (file) => {
      const problems = checkFiles(
        tempDir({ [file]: `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=${FAKE_KEY}\n` }),
      );
      expect(problems).toEqual([
        `${file} sets NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY: remove Clerk keys for local mock runs`,
      ]);
      expect(problems.join()).not.toContain(FAKE_KEY);
    },
  );

  it("refuses a non-local auth mode or a non-loopback API URL", () => {
    const problems = checkFiles(
      tempDir({
        ".env.local": `NEXT_PUBLIC_AUTH_MODE=clerk\nNEXT_PUBLIC_API_URL=http://user:${FAKE_PASSWORD}@api.example.com\n`,
      }),
    );
    expect(problems).toEqual([
      ".env.local sets NEXT_PUBLIC_AUTH_MODE to a value other than local",
      ".env.local sets NEXT_PUBLIC_API_URL to a non-loopback URL",
    ]);
    expect(problems.join()).not.toContain(FAKE_PASSWORD);
  });

  it("refuses cypress.env.json", () => {
    expect(checkFiles(tempDir({ "cypress.env.json": "{}" }))).toEqual([
      "cypress.env.json exists: Cypress overrides are not allowed in this run",
    ]);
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

  it("refuses a non-loopback base URL from the environment", () => {
    expect(() =>
      buildCypressArgs([], { CYPRESS_BASE_URL: "https://example.com" }),
    ).toThrow("the Cypress base URL must be a loopback URL");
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
    ["--key", FAKE_TOKEN],
    [`--key=${FAKE_TOKEN}`],
    ["--browser=chrome"],
    ["cypress/e2e/a.cy.ts"],
  ])("rejects %s without printing it", (...argv) => {
    expect(() => buildCypressArgs(argv)).toThrow(
      /^argument 1 is not supported/,
    );
    try {
      buildCypressArgs(argv);
    } catch (error) {
      expect((error as Error).message).not.toContain(FAKE_TOKEN);
    }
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
  it("refuses a missing local environment before starting Cypress", async () => {
    const q = quietOut();
    expect(await run([], {}, q.out, tempDir())).toBe(1);
    expect(q.errors).toEqual([
      "e2e:local-http1: NEXT_PUBLIC_AUTH_MODE must be set to local",
      "e2e:local-http1: NEXT_PUBLIC_API_URL must be set to a loopback URL without credentials, query or fragment",
    ]);
    expect(q.logs).toEqual([]);
  });

  it("refuses CI before starting Cypress", async () => {
    const q = quietOut();
    expect(await run([], { ...LOCAL, CI: "true" }, q.out, tempDir())).toBe(1);
    expect(q.errors.join()).toMatch(/CI or GITHUB_ACTIONS is set/);
    expect(q.logs).toEqual([]);
  });

  it("refuses an env file problem before starting Cypress", async () => {
    const q = quietOut();
    const dir = tempDir({ ".env.local": `CLERK_SECRET_KEY=${FAKE_KEY}\n` });
    expect(await run([], LOCAL, q.out, dir)).toBe(1);
    expect(q.errors).toEqual([
      "e2e:local-http1: .env.local sets CLERK_SECRET_KEY: remove Clerk keys for local mock runs",
    ]);
    expect(q.logs).toEqual([]);
  });

  it("refuses an unsupported argument before starting Cypress", async () => {
    const q = quietOut();
    expect(
      await run(["--record", "--key", FAKE_TOKEN], LOCAL, q.out, tempDir()),
    ).toBe(1);
    expect(q.errors.join()).toMatch(/argument 1 is not supported/);
    expect(q.errors.join()).not.toContain(FAKE_TOKEN);
    expect(q.logs).toEqual([]);
  });

  it("exits 1 from the command line without the local environment", async () => {
    const result = await promisify(execFile)(process.execPath, [scriptPath], {
      env: { NODE_ENV: "test", PATH: process.env.PATH ?? "" },
    }).catch((error: { code: number; stderr: string }) => error);
    expect(result).toMatchObject({ code: 1 });
    expect((result as { stderr: string }).stderr).toMatch(
      /NEXT_PUBLIC_AUTH_MODE must be set to local/,
    );
  });
});
