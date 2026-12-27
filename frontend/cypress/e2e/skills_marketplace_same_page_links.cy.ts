/// <reference types="cypress" />

import { setupCommonPageTestHooks } from "../support/testHooks";

// A link to /skills/marketplace (the sidebar or the user menu), clicked while
// the page shows filters or a page number, must move the page to what the
// link points at, and the page must not write its old filters back.
// These checks prove a race, so a retry could hide a real failure.
describe(
  "/skills/marketplace follows links to the same page",
  {
    retries: { runMode: 0, openMode: 0 },
  },
  () => {
    const apiBase = "**/api/v1";
    // A cold Next.js dev server can take minutes to compile the page on its
    // first visit. Page load gets its own long timeout, so a slow compile fails
    // as a page load timeout and never as a marketplace assertion.
    const pageLoadTimeoutMs = 180_000;
    const filteredUrl = "/skills/marketplace?search=deploy&risk=high&page=3";
    // Long enough for a stale router.replace to land if the page sends one.
    const settleMs = 1_500;

    setupCommonPageTestHooks(apiBase);

    const skill = (id: string) => ({
      id,
      organization_id: "org1",
      name: `Skill ${id}`,
      description: "Test skill",
      category: "testing",
      risk: "high",
      source: "test",
      source_url: `https://example.com/${id}`,
      created_at: "2026-02-10T00:00:00Z",
      updated_at: "2026-02-10T00:00:00Z",
      installed: false,
    });

    beforeEach(() => {
      cy.intercept("GET", `${apiBase}/gateways*`, {
        statusCode: 200,
        body: {
          items: [
            {
              id: "gw-1",
              organization_id: "org1",
              name: "Gateway 1",
              url: "http://gateway.test",
              workspace_root: "/workspace",
              created_at: "2026-02-10T00:00:00Z",
              updated_at: "2026-02-10T00:00:00Z",
            },
          ],
          total: 1,
          limit: 200,
          offset: 0,
        },
      }).as("gatewaysList");
      cy.intercept("GET", `${apiBase}/skills/packs*`, {
        statusCode: 200,
        body: [],
      }).as("packsList");
      // 200 skills in all, so page 3 of 8 is a real page.
      cy.intercept("GET", `${apiBase}/skills/marketplace*`, {
        statusCode: 200,
        headers: {
          "x-total-count": "200",
          "access-control-expose-headers": "x-total-count",
        },
        body: [skill("s1"), skill("s2")],
      }).as("skillsList");
    });

    const visitFiltered = () => {
      cy.loginWithLocalAuth();
      cy.visit(filteredUrl, { timeout: pageLoadTimeoutMs });
      cy.waitForAppLoaded();
      cy.wait(["@usersMe", "@gatewaysList"], { timeout: pageLoadTimeoutMs });
      searchBox().should("have.value", "deploy");
      cy.contains(/Page 3 of/).should("be.visible");
    };

    const searchBox = () => cy.get("input[placeholder^='Search by name']");

    const sidebarMarketplaceLink = () =>
      cy.get("aside a[href='/skills/marketplace']").filter(":visible").first();

    /** The bare page: no filters, page 1, and it stays that way. */
    const expectBarePage = () => {
      cy.location("search").should("eq", "");
      searchBox().should("have.value", "");
      cy.contains(/Page 1 of/).should("be.visible");
      cy.wait(settleMs);
      cy.location("search").should("eq", "");
      searchBox().should("have.value", "");
      cy.get("@skillsList.all").then((calls) => {
        const listUrls = (calls as unknown as { request: { url: string } }[])
          .map((call) => new URL(call.request.url))
          .filter((url) => url.searchParams.has("limit"));
        const last = listUrls[listUrls.length - 1];
        expect(last.searchParams.get("offset")).to.eq("0");
        expect(last.searchParams.has("search")).to.eq(false);
        expect(last.searchParams.get("risk")).to.eq("safe");
      });
    };

    /** Like opening the link in a new tab: this tab must not navigate. */
    const blockModifiedClickNavigation = () => {
      cy.window().then((win) => {
        win.addEventListener(
          "click",
          (event) => {
            if (event.ctrlKey || event.metaKey) {
              event.preventDefault();
            }
          },
          true,
        );
      });
    };

    it("clears the filters and page when the sidebar link is clicked", () => {
      visitFiltered();

      sidebarMarketplaceLink().click();

      expectBarePage();
    });

    it("clears the filters and page from the user menu link", () => {
      visitFiltered();

      cy.get("button[aria-label='Open user menu']").click();
      cy.contains("a", /^Skills marketplace$/).click();

      expectBarePage();
    });

    it("follows back and forward after the link", () => {
      visitFiltered();
      sidebarMarketplaceLink().click();
      expectBarePage();

      cy.go("back");
      cy.location("search").should("eq", "?search=deploy&risk=high&page=3");
      searchBox().should("have.value", "deploy");
      cy.contains(/Page 3 of/).should("be.visible");

      cy.go("forward");
      expectBarePage();
    });

    for (const modifier of ["ctrlKey", "metaKey"] as const) {
      it(`ignores a ${modifier === "ctrlKey" ? "Ctrl" : "Cmd"}+click, which opens a new tab`, () => {
        visitFiltered();
        blockModifiedClickNavigation();

        sidebarMarketplaceLink().click({ [modifier]: true });
        cy.wait(settleMs);
        cy.location("search").should("eq", "?search=deploy&risk=high&page=3");
        searchBox().should("have.value", "deploy");

        // Typing afterwards still works and the URL follows it.
        searchBox().clear().type("x");
        cy.location("search").should("eq", "?search=x&risk=high");
        cy.wait(settleMs);
        searchBox().should("have.value", "x");
        cy.location("search").should("eq", "?search=x&risk=high");
      });
    }

    it("lets the link win when it is clicked right after typing", () => {
      visitFiltered();

      searchBox().clear().type("abc", { delay: 0 });
      sidebarMarketplaceLink().click();

      expectBarePage();
    });
  },
);
