import { useSyncExternalStore } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearLocalAuthToken, setLocalAuthToken } from "@/auth/localAuth";
import { DashboardShell } from "@/components/templates/DashboardShell";

import OnboardingPage from "./page";

/** A tiny client-side router, so the real page and the real shell can bounce. */
const nav = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const state = { path: "/onboarding", visited: [] as string[] };
  return {
    state,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    go: (path: string) => {
      state.path = path;
      state.visited.push(path);
      listeners.forEach((listener) => listener());
    },
  };
});

vi.mock("next/navigation", async () => {
  const React = await import("react");
  const router = { replace: nav.go, push: nav.go };
  const path = () => nav.state.path;
  return {
    useRouter: () => router,
    usePathname: () => React.useSyncExternalStore(nav.subscribe, path, path),
  };
});

vi.mock("@/components/organisms/OrgSwitcher", () => ({
  OrgSwitcher: () => null,
}));

function App() {
  const path = useSyncExternalStore(nav.subscribe, () => nav.state.path);
  if (path === "/onboarding") return <OnboardingPage />;
  return (
    <DashboardShell>
      <p>dashboard body</p>
    </DashboardShell>
  );
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });

const newUser = {
  id: "u1",
  clerk_user_id: "local-auth-user",
  email: "local@example.com",
  name: "Local User",
  preferred_name: null as string | null,
  timezone: null as string | null,
  is_super_admin: false,
};

type Patch = (body: object) => Response | Promise<Response>;

/** Serves `/users/me` from one row; `onPatch` decides what a save does. */
const stubBackend = (onPatch: (save: Patch) => Patch) => {
  let row = { ...newUser };
  let reads = 0;
  const save: Patch = (body) => {
    row = { ...row, ...body };
    return json(row);
  };
  const patch = onPatch(save);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) => {
      await new Promise((resolve) => setTimeout(resolve, 10));
      if (init?.method === "PATCH") {
        return patch(JSON.parse(String(init.body)) as object);
      }
      reads += 1;
      return json(row);
    }),
  );
  return { reads: () => reads };
};

const fillAndSave = async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: 15_000, retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
  await waitFor(() =>
    expect(screen.getByDisplayValue("Local User")).toBeEnabled(),
  );
  fireEvent.click(screen.getByLabelText("Select timezone"));
  fireEvent.click(await screen.findByText("Asia/Bangkok"));
  fireEvent.click(screen.getByRole("button", { name: /save profile/i }));
};

const settle = () => new Promise((resolve) => setTimeout(resolve, 150));

describe("OnboardingPage save", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_AUTH_MODE", "local");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://localhost:8000");
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    Element.prototype.scrollIntoView = () => {};
    setLocalAuthToken("test-token");
    nav.state.path = "/onboarding";
    nav.state.visited = [];
  });

  afterEach(() => {
    cleanup();
    clearLocalAuthToken();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("opens the dashboard without bouncing back to onboarding", async () => {
    const backend = stubBackend((save) => save);
    await fillAndSave();

    expect(await screen.findByText("dashboard body")).toBeInTheDocument();
    // Wait for the shell's own refetch, then make sure nobody navigated again.
    await waitFor(() => expect(backend.reads()).toBeGreaterThanOrEqual(2));
    await settle();

    expect(screen.getByText("dashboard body")).toBeInTheDocument();
    expect(nav.state.visited).not.toContain("/onboarding");
  });

  it("stays put and explains a mutation-guard rejection", async () => {
    stubBackend(
      () => () =>
        json(
          {
            detail: { code: "mutations_hard_disabled", message: "ADR-23 D8" },
            code: "mutations_hard_disabled",
          },
          405,
        ),
    );
    await fillAndSave();

    expect(
      await screen.findByText(
        "This action is turned off on this server. Nothing was changed.",
      ),
    ).toBeInTheDocument();
    await settle();
    expect(nav.state.visited).toEqual([]);
    expect(screen.getByRole("button", { name: /save profile/i })).toBeEnabled();
  });

  it("stays put when the backend cannot be reached", async () => {
    stubBackend(() => () => {
      throw new TypeError("Failed to fetch");
    });
    await fillAndSave();

    expect(await screen.findByText("Failed to fetch")).toBeInTheDocument();
    await settle();
    expect(nav.state.visited).toEqual([]);
  });
});
