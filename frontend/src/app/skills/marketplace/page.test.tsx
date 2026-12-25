import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import SkillsMarketplacePage from "./page";

const navigation = vi.hoisted(() => ({
  search: "",
  replace: vi.fn(),
}));

const api = vi.hoisted(() => ({
  gateways: [] as { id: string; name: string }[],
  skillsParams: [] as Record<string, unknown>[],
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/skills/marketplace",
  useRouter: () => ({
    push: vi.fn(),
    replace: navigation.replace,
    prefetch: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
  }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: React.PropsWithChildren<{ href: string }>) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

vi.mock("@/auth/clerk", () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn: true }),
}));

vi.mock("@/lib/use-organization-membership", () => ({
  useOrganizationMembership: () => ({ isAdmin: true }),
}));

vi.mock("@/lib/use-url-sorting", () => ({
  useUrlSorting: () => ({ sorting: [], onSortingChange: vi.fn() }),
}));

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

vi.mock("@/components/templates/DashboardPageLayout", () => ({
  DashboardPageLayout: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
}));

vi.mock("@/components/skills/MarketplaceSkillsTable", () => ({
  MarketplaceSkillsTable: () => null,
}));

vi.mock("@/components/skills/SkillInstallDialog", () => ({
  SkillInstallDialog: () => null,
}));

vi.mock("@/api/generated/gateways/gateways", () => ({
  useListGatewaysApiV1GatewaysGet: () =>
    api.gateways.length > 0
      ? { data: { status: 200, data: { items: api.gateways } } }
      : { data: undefined },
}));

vi.mock("@/api/generated/skills/skills", () => ({
  useListSkillPacksApiV1SkillsPacksGet: () => ({ data: undefined }),
}));

vi.mock("@/api/generated/skills-marketplace/skills-marketplace", () => {
  const mutation = () => ({
    mutateAsync: vi.fn(),
    isPending: false,
    error: null,
  });
  return {
    listMarketplaceSkillsApiV1SkillsMarketplaceGet: vi.fn(async () => ({
      status: 200,
      data: [],
    })),
    useListMarketplaceSkillsApiV1SkillsMarketplaceGet: (
      params: Record<string, unknown>,
    ) => {
      api.skillsParams.push(params);
      return { data: undefined, isLoading: false, error: null };
    },
    useInstallMarketplaceSkillApiV1SkillsMarketplaceSkillIdInstallPost:
      mutation,
    useUninstallMarketplaceSkillApiV1SkillsMarketplaceSkillIdUninstallPost:
      mutation,
  };
});

const lastListParams = () =>
  api.skillsParams.filter((params) => "limit" in params).at(-1);

const replacedUrls = () =>
  navigation.replace.mock.calls.map(([url]) => String(url));

describe("/skills/marketplace page number from the URL", () => {
  beforeEach(() => {
    navigation.replace.mockClear();
    api.skillsParams.length = 0;
  });

  afterEach(() => {
    cleanup();
    api.gateways = [];
  });

  it("keeps ?page=3 on first load instead of jumping back to page 1", () => {
    navigation.search = "page=3";
    api.gateways = [{ id: "gw-1", name: "Gateway 1" }];

    render(<SkillsMarketplacePage />);

    expect(screen.getByText("Page 3")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ limit: 25, offset: 50 });
    expect(replacedUrls()).toEqual([]);
  });

  it("keeps ?page=3 when the gateway list finishes loading after the first render", () => {
    navigation.search = "page=3&limit=50";
    api.gateways = [];

    const { rerender } = render(<SkillsMarketplacePage />);

    api.gateways = [{ id: "gw-1", name: "Gateway 1" }];
    rerender(<SkillsMarketplacePage />);

    expect(screen.getByText("Page 3")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({
      gateway_id: "gw-1",
      limit: 50,
      offset: 100,
    });
    expect(replacedUrls()).toEqual([]);
  });

  it("still goes back to page 1 when the search filter changes", () => {
    navigation.search = "page=3";
    api.gateways = [{ id: "gw-1", name: "Gateway 1" }];

    render(<SkillsMarketplacePage />);

    fireEvent.change(screen.getByPlaceholderText(/search/i), {
      target: { value: "deploy" },
    });

    expect(screen.getByText("Page 1")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ offset: 0, search: "deploy" });
  });

  it("still goes back to page 1 when the gateway switches to another one", () => {
    navigation.search = "page=3";
    api.gateways = [{ id: "gw-1", name: "Gateway 1" }];

    const { rerender } = render(<SkillsMarketplacePage />);

    api.gateways = [{ id: "gw-2", name: "Gateway 2" }];
    rerender(<SkillsMarketplacePage />);

    expect(screen.getByText("Page 1")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ gateway_id: "gw-2", offset: 0 });
  });
});

/**
 * Browser back/forward: the browser moves window.location and fires
 * popstate, then Next updates useSearchParams (as a transition, so it can
 * render after the popstate handler). Both steps are simulated in that order.
 */
const goBackOrForwardTo = (
  search: string,
  rerender: (ui: React.ReactElement) => void,
) => {
  window.history.replaceState(
    null,
    "",
    search ? `/skills/marketplace?${search}` : "/skills/marketplace",
  );
  act(() => {
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  navigation.search = search;
  rerender(<SkillsMarketplacePage />);
};

describe("/skills/marketplace follows browser back/forward", () => {
  beforeEach(() => {
    navigation.replace.mockClear();
    api.skillsParams.length = 0;
    api.gateways = [{ id: "gw-1", name: "Gateway 1" }];
  });

  afterEach(() => {
    cleanup();
    api.gateways = [];
    window.history.replaceState(null, "", "/");
  });

  it("shows the page from the URL after back and then forward", () => {
    navigation.search = "page=5";
    const { rerender } = render(<SkillsMarketplacePage />);
    expect(screen.getByText("Page 5")).toBeInTheDocument();

    goBackOrForwardTo("page=3", rerender);
    expect(screen.getByText("Page 3")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ offset: 50 });

    goBackOrForwardTo("", rerender);
    expect(screen.getByText("Page 1")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ offset: 0 });

    goBackOrForwardTo("page=5", rerender);
    expect(screen.getByText("Page 5")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ offset: 100 });

    // The page never writes its old state back over the URL it moved to.
    expect(replacedUrls()).toEqual([]);
  });

  it("keeps the URL page when back also changes the filters", () => {
    navigation.search = "search=deploy&limit=50";
    const { rerender } = render(<SkillsMarketplacePage />);

    goBackOrForwardTo("page=3", rerender);

    expect(screen.getByPlaceholderText(/search/i)).toHaveValue("");
    expect(screen.getByText("Page 3")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ limit: 25, offset: 50 });
    expect(lastListParams()).not.toHaveProperty("search");
    expect(replacedUrls()).toEqual([]);
  });

  it("keeps the URL page when back moves to another skill pack", () => {
    navigation.search = "packId=pack-a";
    const { rerender } = render(<SkillsMarketplacePage />);

    goBackOrForwardTo("packId=pack-b&page=2", rerender);

    expect(screen.getByText("Page 2")).toBeInTheDocument();
    expect(lastListParams()).toMatchObject({ pack_id: "pack-b", offset: 25 });
    expect(replacedUrls()).toEqual([]);
  });

  it("does not read its own lagging URL update back into the search box", () => {
    navigation.search = "";
    const { rerender } = render(<SkillsMarketplacePage />);

    fireEvent.change(screen.getByPlaceholderText(/search/i), {
      target: { value: "de" },
    });
    // The URL from an earlier keystroke arrives late, with no popstate.
    navigation.search = "search=d";
    rerender(<SkillsMarketplacePage />);

    expect(screen.getByPlaceholderText(/search/i)).toHaveValue("de");
    expect(lastListParams()).toMatchObject({ search: "de" });
  });
});
