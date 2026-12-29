import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, customFetch } from "@/api/mutator";

const respondWith = (status: number, body: unknown) => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(body), {
          status,
          headers: { "content-type": "application/json" },
        }),
    ),
  );
};

const errorFrom = async (): Promise<ApiError> => {
  try {
    await customFetch("/api/v1/users/me", { method: "PATCH", body: "{}" });
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
  throw new Error("expected customFetch to reject");
};

describe("customFetch error messages", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://localhost:8000");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("explains a mutation-guard rejection", async () => {
    const body = {
      detail: {
        code: "mutations_hard_disabled",
        message: "Write/action routes are hard-disabled (ADR-23 D8).",
      },
      code: "mutations_hard_disabled",
      retryable: false,
    };
    respondWith(405, body);

    const error = await errorFrom();

    expect(error.message).toBe(
      "This action is turned off on this server. Nothing was changed.",
    );
    expect(error.status).toBe(405);
    expect(error.data).toEqual(body);
  });

  it("never shows server text from an object detail", async () => {
    respondWith(405, {
      detail: {
        code: "mutations_hard_disabled",
        message: "token=super-secret",
      },
    });

    expect((await errorFrom()).message).not.toContain("super-secret");
  });

  it.each([
    ["an unknown code", { code: "db_error", message: "password=hunter2" }],
    ["no code", { message: "password=hunter2" }],
    ["a non-string code", { code: 405, message: "password=hunter2" }],
    ["an inherited key", { code: "constructor", message: "password=hunter2" }],
  ])("keeps the generic message for %s", async (_label, detail) => {
    respondWith(500, { detail });

    expect((await errorFrom()).message).toBe("Request failed");
  });

  it("keeps string and validation details as they were", async () => {
    respondWith(404, { detail: "Not found" });
    expect((await errorFrom()).message).toBe("Not found");

    respondWith(422, { detail: [{ msg: "Field required" }] });
    expect((await errorFrom()).message).toBe("Field required");
  });
});
