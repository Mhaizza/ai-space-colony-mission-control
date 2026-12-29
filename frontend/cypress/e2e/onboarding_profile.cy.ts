/// <reference types="cypress" />

import { setupCommonPageTestHooks } from "../support/testHooks";

describe("/onboarding profile save", () => {
  const apiBase = "**/api/v1";
  const pageLoadTimeoutMs = 60_000;
  // Long enough for a wrong redirect to show up after the profile is read again.
  const settleMs = 1_000;

  const newUser = {
    id: "u1",
    clerk_user_id: "local-auth-user",
    email: "local-auth-user@example.com",
    name: "Local User",
    preferred_name: null,
    timezone: null,
    is_super_admin: false,
  };

  setupCommonPageTestHooks(apiBase);

  let profile: Record<string, unknown>;

  beforeEach(() => {
    profile = { ...newUser };
    cy.intercept("GET", `${apiBase}/users/me*`, (req) => {
      req.reply({ statusCode: 200, body: profile });
    }).as("usersMe");
  });

  const fillAndSave = () => {
    cy.loginWithLocalAuth();
    cy.visit("/onboarding", { timeout: pageLoadTimeoutMs });
    cy.waitForAppLoaded();
    cy.wait("@usersMe", { timeout: pageLoadTimeoutMs });
    cy.get("button[aria-label='Select timezone']").click();
    cy.get("input[placeholder='Search timezones...']").type("Asia/Bangkok");
    cy.contains("[role='option']", "Asia/Bangkok").click();
    cy.contains("button", "Save Profile").should("be.enabled").click();
  };

  it("explains a blocked save and stays on the page", () => {
    cy.intercept("PATCH", `${apiBase}/users/me`, {
      statusCode: 405,
      body: {
        detail: { code: "mutations_hard_disabled", message: "ADR-23 D8" },
        code: "mutations_hard_disabled",
        retryable: false,
      },
    }).as("saveProfile");

    fillAndSave();

    cy.wait("@saveProfile");
    cy.contains(
      "This action is turned off on this server. Nothing was changed.",
    ).should("be.visible");
    cy.location("pathname").should("eq", "/onboarding");
  });

  it("opens the dashboard once after a successful save", () => {
    cy.intercept("PATCH", `${apiBase}/users/me`, (req) => {
      profile = { ...profile, ...(req.body as Record<string, unknown>) };
      req.reply({ statusCode: 200, body: profile });
    }).as("saveProfile");

    const visited: string[] = [];
    cy.on("url:changed", (url) => {
      visited.push(new URL(url).pathname);
    });
    fillAndSave();

    cy.wait("@saveProfile").its("request.body").should("deep.equal", {
      name: "Local User",
      preferred_name: "Local User",
      timezone: "Asia/Bangkok",
    });
    cy.location("pathname", { timeout: pageLoadTimeoutMs }).should(
      "eq",
      "/dashboard",
    );
    cy.wait(settleMs);
    cy.location("pathname").should("eq", "/dashboard");
    cy.then(() => {
      const afterFirstDashboard = visited.slice(visited.indexOf("/dashboard"));
      expect(afterFirstDashboard).not.to.include("/onboarding");
    });
  });
});
