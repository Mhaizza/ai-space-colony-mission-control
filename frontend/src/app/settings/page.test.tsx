import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearLocalAuthToken, setLocalAuthToken } from "@/auth/localAuth";

import SettingsPage from "./page";

const replace = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  usePathname: () => "/settings",
}));

vi.mock("@/components/templates/DashboardPageLayout", () => ({
  DashboardPageLayout: ({ children }: { children: React.ReactNode }) => (
    <main>{children}</main>
  ),
}));

const blockedMessage =
  "This action is turned off on this server. Nothing was changed.";

const profile = {
  id: "u1",
  clerk_user_id: "local-auth-user",
  email: "local@example.com",
  name: "Boss",
  preferred_name: "Boss",
  timezone: "Asia/Bangkok",
  is_super_admin: false,
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });

const blocked = () =>
  json(
    {
      detail: { code: "mutations_hard_disabled", message: "ADR-23 D8" },
      code: "mutations_hard_disabled",
    },
    405,
  );

const unreachable = () => {
  throw new TypeError("Failed to fetch");
};

/** Every read returns the profile; `onWrite` answers PATCH and DELETE. */
const stubBackend = (onWrite: () => Response) => {
  const writes: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method === "GET") return json(profile);
      writes.push(method);
      return onWrite();
    }),
  );
  return writes;
};

const renderSettings = async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <SettingsPage />
    </QueryClientProvider>,
  );
  await screen.findByDisplayValue("Boss");
};

describe("SettingsPage", () => {
  let unhandled: unknown[];
  const recordUnhandled = (reason: unknown) => {
    unhandled.push(reason);
  };

  /** Node reports an unhandled rejection only after the current turn. */
  const expectNoUnhandledRejection = async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(unhandled).toEqual([]);
  };

  beforeEach(() => {
    unhandled = [];
    process.on("unhandledRejection", recordUnhandled);
    vi.stubEnv("NEXT_PUBLIC_AUTH_MODE", "local");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://localhost:8000");
    setLocalAuthToken("test-token");
    replace.mockReset();
  });

  afterEach(() => {
    process.off("unhandledRejection", recordUnhandled);
    cleanup();
    clearLocalAuthToken();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it.each([
    ["the mutation guard blocks it", blocked, blockedMessage],
    ["the backend cannot be reached", unreachable, "Failed to fetch"],
  ])("handles a rejected save when %s", async (_label, onWrite, message) => {
    const writes = stubBackend(onWrite);
    await renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

    expect(await screen.findByText(message)).toBeInTheDocument();
    await expectNoUnhandledRejection();
    expect(writes).toEqual(["PATCH"]);
    expect(screen.queryByText("Settings saved.")).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Boss")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save settings" })).toBeEnabled();
  });

  it("confirms a successful save", async () => {
    stubBackend(() => json(profile));
    await renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

    expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
    await expectNoUnhandledRejection();
  });

  it("keeps the account and the dialog open when delete is blocked", async () => {
    const writes = stubBackend(blocked);
    await renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "Delete account" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Delete account" }),
    );

    expect(await within(dialog).findByText(blockedMessage)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        within(dialog).getByRole("button", { name: "Delete account" }),
      ).toBeEnabled(),
    );
    await expectNoUnhandledRejection();
    expect(writes).toEqual(["DELETE"]);
    expect(replace).not.toHaveBeenCalled();
  });
});
