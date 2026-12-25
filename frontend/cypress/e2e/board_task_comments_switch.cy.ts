/// <reference types="cypress" />

// Switching tasks quickly must never show one task's comments in another
// task's panel, whether the old task's comments load late or a comment
// posted on it is saved late.
// These checks prove a race, so a retry could hide a real failure.
describe(
  "/boards/:id task comments when switching tasks",
  {
    retries: { runMode: 0, openMode: 0 },
  },
  () => {
    const apiBase = "**/api/v1";
    // Same key and token as cy.loginWithLocalAuth() in cypress/support.
    const localAuthStorageKey = "mc_local_auth_token";
    const localAuthToken =
      "cypress-local-auth-token-0123456789-0123456789-0123456789x";
    // A cold Next.js dev server can take minutes to compile the board page on
    // its first visit. Page load gets its own long timeout, so a slow compile
    // fails as a page load timeout and never as a comments assertion.
    const pageLoadTimeoutMs = 180_000;

    const task = (id: string, title: string) => ({
      id,
      board_id: "b1",
      title,
      description: "",
      status: "inbox",
      priority: "medium",
      due_at: null,
      assigned_agent_id: null,
      depends_on_task_ids: [],
      created_by_user_id: null,
      in_progress_at: null,
      created_at: "2026-02-11T00:00:00Z",
      updated_at: "2026-02-11T00:00:00Z",
      blocked_by_task_ids: [],
      is_blocked: false,
      assignee: null,
      approvals_count: 0,
      approvals_pending_count: 0,
    });

    const comment = (id: string, taskId: string, message: string) => ({
      id,
      task_id: taskId,
      message,
      agent_id: null,
      created_at: "2026-02-11T00:00:00Z",
    });

    const commentList = (items: unknown[]) => ({
      items,
      total: items.length,
      limit: 200,
      offset: 0,
    });

    function stubBoard() {
      const emptySse = {
        statusCode: 200,
        headers: { "content-type": "text/event-stream" },
        body: "",
      };
      cy.intercept("GET", `${apiBase}/boards/*/tasks/stream*`, emptySse);
      cy.intercept("GET", `${apiBase}/boards/*/approvals/stream*`, emptySse);
      cy.intercept("GET", `${apiBase}/boards/*/memory/stream*`, emptySse);
      cy.intercept("GET", `${apiBase}/agents/stream*`, emptySse);

      cy.intercept("GET", `${apiBase}/organizations/me/member*`, {
        statusCode: 200,
        body: {
          id: "m1",
          organization_id: "o1",
          user_id: "u1",
          role: "owner",
          all_boards_read: true,
          all_boards_write: true,
          created_at: "2026-02-11T00:00:00Z",
          updated_at: "2026-02-11T00:00:00Z",
          board_access: [{ board_id: "b1", can_read: true, can_write: true }],
        },
      });
      cy.intercept("GET", `${apiBase}/users/me*`, {
        statusCode: 200,
        body: {
          id: "u1",
          clerk_user_id: "clerk_u1",
          email: "local-auth-user@example.com",
          name: "Jane Test",
          preferred_name: "Jane",
          timezone: "America/New_York",
          is_super_admin: false,
        },
      });
      cy.intercept("GET", `${apiBase}/organizations/me/list*`, {
        statusCode: 200,
        body: [{ id: "o1", name: "Personal", role: "owner", is_active: true }],
      });
      cy.intercept("GET", `${apiBase}/tags*`, {
        statusCode: 200,
        body: { items: [], total: 0, limit: 200, offset: 0 },
      });
      cy.intercept("GET", `${apiBase}/organizations/me/custom-fields*`, {
        statusCode: 200,
        body: [],
      });
      cy.intercept("GET", `${apiBase}/boards/b1/snapshot*`, {
        statusCode: 200,
        body: {
          board: {
            id: "b1",
            name: "Demo Board",
            slug: "demo-board",
            description: "Demo",
            gateway_id: "g1",
            board_group_id: null,
            board_type: "general",
            objective: null,
            success_metrics: null,
            target_date: null,
            goal_confirmed: true,
            goal_source: "test",
            organization_id: "o1",
            created_at: "2026-02-11T00:00:00Z",
            updated_at: "2026-02-11T00:00:00Z",
          },
          tasks: [task("t1", "Task A"), task("t2", "Task B")],
          agents: [],
          approvals: [],
          chat_messages: [],
          pending_approvals_count: 0,
        },
      }).as("snapshot");
      cy.intercept("GET", `${apiBase}/boards/b1/group-snapshot*`, {
        statusCode: 200,
        body: { group: null, boards: [] },
      });
    }

    // Test-only probe in the page's own window: it wraps window.fetch (which
    // the app's API client calls) and counts, for the comments of t1 and t2,
    // each request the app sends and each JSON body the app has finished
    // reading. "done" is counted in a task queued after the body was read, so
    // by then the app's own code waiting on that body has run as well.
    type CommentsProbe = {
      sent: Record<string, number>;
      done: Record<string, number>;
    };
    type ProbeWindow = Cypress.AUTWindow & { commentsProbe?: CommentsProbe };

    function probeKey(method: string, url: string) {
      const match = /\/boards\/b1\/tasks\/(t[12])\/comments(?:[/?]|$)/.exec(
        url,
      );
      return match ? `${method.toUpperCase()}_${match[1]}` : null;
    }

    function installCommentsProbe(win: Cypress.AUTWindow) {
      const probe: CommentsProbe = { sent: {}, done: {} };
      (win as ProbeWindow).commentsProbe = probe;
      const originalFetch = win.fetch.bind(win);
      win.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof win.URL
              ? input.href
              : (input as Request).url;
        const method =
          init?.method ??
          (typeof input === "object" && "method" in input
            ? (input as Request).method
            : "GET");
        const key = probeKey(method, url);
        if (!key) return originalFetch(input, init);
        probe.sent[key] = (probe.sent[key] ?? 0) + 1;
        const response = await originalFetch(input, init);
        const readJson = response.json.bind(response);
        response.json = () =>
          readJson().then((data: unknown) => {
            win.setTimeout(() => {
              probe.done[key] = (probe.done[key] ?? 0) + 1;
            }, 0);
            return data;
          });
        return response;
      };
    }

    function probeCount(kind: "sent" | "done", key: string) {
      return cy
        .window({ log: false })
        .then((win) => (win as ProbeWindow).commentsProbe?.[kind][key] ?? 0);
    }

    // Waits until the app has read the body of `key` `count` times, then two
    // more frames so React has rendered what that body changed.
    function waitForAppToHandle(key: string, count: number) {
      cy.log(`wait for app to handle ${key}`);
      cy.window({ log: false }).should((win) => {
        expect(
          (win as ProbeWindow).commentsProbe?.done[key] ?? 0,
          `${key} bodies the app has read`,
        ).to.eq(count);
      });
      cy.window({ log: false }).then(
        (win) =>
          new Cypress.Promise<void>((resolve) => {
            win.requestAnimationFrame(() => {
              win.requestAnimationFrame(() => resolve());
            });
          }),
      );
    }

    function openBoard() {
      cy.log("setup: page load");
      cy.visit("/boards/b1", {
        timeout: pageLoadTimeoutMs,
        onBeforeLoad(win) {
          win.sessionStorage.setItem(localAuthStorageKey, localAuthToken);
          installCommentsProbe(win);
        },
      });
      cy.wait("@snapshot", { timeout: pageLoadTimeoutMs });
      cy.contains("Task A", { timeout: pageLoadTimeoutMs }).should(
        "be.visible",
      );
      cy.contains("Task B").should("be.visible");
      cy.log("scenario");
    }

    // The panel's backdrop closes the task detail, as a click outside it does.
    function closeTaskDetail() {
      cy.get("div.fixed.inset-0.z-40").click("left");
    }

    function taskDetail() {
      return cy.contains(/task detail/i).closest("aside");
    }

    it("shows B's comments when A's comments load after B's", () => {
      stubBoard();
      let aHeldAtProxy = false;
      let releaseA: () => void = () => {};
      const aReleased = new Promise<void>((resolve) => {
        releaseA = resolve;
      });
      cy.intercept("GET", `${apiBase}/boards/b1/tasks/t1/comments*`, (req) => {
        aHeldAtProxy = true;
        return aReleased.then(() =>
          req.reply({
            statusCode: 200,
            body: commentList([comment("c-a", "t1", "comment on A")]),
          }),
        );
      }).as("commentsA");
      cy.intercept("GET", `${apiBase}/boards/b1/tasks/t2/comments*`, {
        statusCode: 200,
        body: commentList([comment("c-b", "t2", "comment on B")]),
      }).as("commentsB");

      openBoard();
      cy.contains("Task A").click();
      // A's request has reached the proxy and is held there.
      cy.wrap(null).should(() => {
        expect(aHeldAtProxy, "A's comments request is held").to.eq(true);
      });
      closeTaskDetail();
      cy.contains("Task B").click();
      cy.wait("@commentsB");
      waitForAppToHandle("GET_t2", 1);
      taskDetail().should("contain.text", "Task B");
      taskDetail().should("contain.text", "comment on B");
      probeCount("done", "GET_t1").should("eq", 0);

      // Only now does A's answer reach the app, while B is open.
      cy.then(() => releaseA());
      cy.wait("@commentsA");
      waitForAppToHandle("GET_t1", 1);

      // Each task was loaded once, so nothing reloaded B after A's answer.
      probeCount("sent", "GET_t1").should("eq", 1);
      probeCount("sent", "GET_t2").should("eq", 1);
      taskDetail().should("contain.text", "Task B");
      taskDetail().should("contain.text", "comment on B");
      taskDetail().should("not.contain.text", "comment on A");
    });

    it("keeps a comment posted on A out of B when it is saved late", () => {
      stubBoard();
      cy.intercept("GET", `${apiBase}/boards/b1/tasks/*/comments*`, {
        statusCode: 200,
        body: commentList([]),
      }).as("comments");
      let postHeldAtProxy = false;
      let releasePost: () => void = () => {};
      const postReleased = new Promise<void>((resolve) => {
        releasePost = resolve;
      });
      cy.intercept("POST", `${apiBase}/boards/b1/tasks/t1/comments`, (req) => {
        postHeldAtProxy = true;
        return postReleased.then(() =>
          req.reply({
            statusCode: 200,
            body: comment("c-new", "t1", req.body.message),
          }),
        );
      }).as("postComment");

      openBoard();
      cy.contains("Task A").click();
      cy.wait("@comments");
      waitForAppToHandle("GET_t1", 1);
      taskDetail().within(() => {
        cy.get("textarea").first().type("new comment on A");
        cy.contains("button", /^Send$/).click();
      });
      // A's post has reached the proxy and is held there.
      cy.wrap(null).should(() => {
        expect(postHeldAtProxy, "A's comment post is held").to.eq(true);
      });
      closeTaskDetail();
      cy.contains("Task B").click();
      cy.wait("@comments");
      waitForAppToHandle("GET_t2", 1);
      taskDetail().should("contain.text", "Task B");
      taskDetail().should("contain.text", "No comments yet.");

      // Only now is A's comment saved, while B is open.
      cy.then(() => releasePost());
      cy.wait("@postComment");
      waitForAppToHandle("POST_t1", 1);

      probeCount("sent", "POST_t1").should("eq", 1);
      probeCount("sent", "GET_t2").should("eq", 1);
      taskDetail().should("contain.text", "Task B");
      taskDetail().should("not.contain.text", "new comment on A");
      taskDetail().should("contain.text", "No comments yet.");
    });
  },
);
