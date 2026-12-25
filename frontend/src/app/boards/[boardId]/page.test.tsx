import React, { useSyncExternalStore } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";

import BoardDetailPage from "./page";

// A router whose replace() really changes the search params, so the page sees
// ?taskId= appear after it opens a task, as it does in the browser.
const navigation = vi.hoisted(() => {
  let search = "";
  let params = new URLSearchParams(search);
  const listeners = new Set<() => void>();
  const setSearch = (next: string) => {
    if (next === search) return;
    search = next;
    params = new URLSearchParams(search);
    listeners.forEach((listener) => listener());
  };
  // When delayed, replace() only queues the URL change until flush(), like a
  // router transition that has not committed yet.
  let delayed = false;
  const queued: string[] = [];
  return {
    replace: vi.fn((url: string) => {
      const query = url.includes("?") ? url.slice(url.indexOf("?") + 1) : "";
      if (delayed) queued.push(query);
      else setSearch(query);
    }),
    setDelayed: (value: boolean) => {
      delayed = value;
      queued.length = 0;
    },
    flush: () => {
      while (queued.length > 0) setSearch(queued.shift() as string);
    },
    setSearch,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getParams: () => params,
  };
});

const api = vi.hoisted(() => ({
  listComments: vi.fn(),
  createComment: vi.fn(),
  pageActive: false,
  // Pushes one SSE event into the open task stream (set while it is open).
  pushTaskEvent: null as ((payload: unknown) => void) | null,
}));

vi.mock("next/navigation", () => {
  const router = {
    push: vi.fn(),
    replace: navigation.replace,
    prefetch: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
  };
  return {
    usePathname: () => "/boards/board-1",
    useParams: () => ({ boardId: "board-1" }),
    useRouter: () => router,
    useSearchParams: () =>
      useSyncExternalStore(
        navigation.subscribe,
        navigation.getParams,
        navigation.getParams,
      ),
  };
});

vi.mock("@/auth/clerk", () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn: true }),
  SignedIn: ({ children }: React.PropsWithChildren) => <>{children}</>,
  SignedOut: () => null,
  SignInButton: () => null,
}));

vi.mock("@/hooks/usePageActive", () => ({
  // Live SSE streams stay off unless a test turns them on.
  usePageActive: () => api.pageActive,
}));

vi.mock("@/components/templates/DashboardShell", () => ({
  DashboardShell: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
}));

vi.mock("@/components/organisms/DashboardSidebar", () => ({
  DashboardSidebar: () => null,
}));

vi.mock("@/components/organisms/TaskBoard", () => ({
  TaskBoard: ({
    tasks,
    onTaskSelect,
  }: {
    tasks: { id: string; title: string }[];
    onTaskSelect: (task: { id: string }) => void;
  }) => (
    <div>
      {tasks.map((task) => (
        <button key={task.id} type="button" onClick={() => onTaskSelect(task)}>
          open {task.title}
        </button>
      ))}
    </div>
  ),
}));

vi.mock("@/components/BoardChatComposer", () => ({
  // A button per composer that sends a fixed message, named by placeholder.
  BoardChatComposer: ({
    placeholder,
    onSend,
  }: {
    placeholder?: string;
    onSend: (message: string) => Promise<boolean>;
  }) => (
    <button type="button" onClick={() => void onSend("new comment")}>
      send {placeholder}
    </button>
  ),
}));

vi.mock("@/components/atoms/Markdown", () => ({
  Markdown: ({ content }: { content: string }) => <span>{content}</span>,
}));

vi.mock("./TaskCustomFieldsEditor", () => ({
  TaskCustomFieldsEditor: () => null,
}));

const task = (id: string, title: string) => ({
  id,
  board_id: "board-1",
  title,
  description: null,
  status: "inbox",
  priority: "medium",
  due_at: null,
  assigned_agent_id: null,
  depends_on_task_ids: [],
  blocked_by_task_ids: [],
  is_blocked: false,
  tag_ids: [],
  tags: [],
  custom_field_values: {},
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
});

vi.mock("@/api/generated/boards/boards", () => ({
  getBoardSnapshotApiV1BoardsBoardIdSnapshotGet: vi.fn(async () => ({
    status: 200,
    data: {
      board: { id: "board-1", name: "Board", slug: "board" },
      tasks: [task("task-a", "Task A"), task("task-b", "Task B")],
      agents: [],
      approvals: [],
      chat_messages: [],
    },
  })),
  getBoardGroupSnapshotApiV1BoardsBoardIdGroupSnapshotGet: vi.fn(async () => ({
    status: 404,
    data: null,
  })),
}));

vi.mock("@/api/generated/tasks/tasks", () => ({
  listTaskCommentsApiV1BoardsBoardIdTasksTaskIdCommentsGet: api.listComments,
  createTaskApiV1BoardsBoardIdTasksPost: vi.fn(),
  createTaskCommentApiV1BoardsBoardIdTasksTaskIdCommentsPost: api.createComment,
  deleteTaskApiV1BoardsBoardIdTasksTaskIdDelete: vi.fn(),
  streamTasksApiV1BoardsBoardIdTasksStreamGet: vi.fn(async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        api.pushTaskEvent = (payload) =>
          controller.enqueue(
            encoder.encode(`event: task\ndata: ${JSON.stringify(payload)}\n\n`),
          );
      },
    });
    return { status: 200, data: new Response(body) };
  }),
  updateTaskApiV1BoardsBoardIdTasksTaskIdPatch: vi.fn(),
}));

vi.mock("@/api/generated/agents/agents", () => ({
  streamAgentsApiV1AgentsStreamGet: vi.fn(() => new Promise(() => {})),
}));

vi.mock("@/api/generated/approvals/approvals", () => ({
  streamApprovalsApiV1BoardsBoardIdApprovalsStreamGet: vi.fn(
    () => new Promise(() => {}),
  ),
  updateApprovalApiV1BoardsBoardIdApprovalsApprovalIdPatch: vi.fn(),
}));

vi.mock("@/api/generated/activity/activity", () => ({
  listActivityApiV1ActivityGet: vi.fn(async () => ({
    status: 200,
    data: { items: [] },
  })),
}));

vi.mock("@/api/generated/board-memory/board-memory", () => ({
  createBoardMemoryApiV1BoardsBoardIdMemoryPost: vi.fn(),
  streamBoardMemoryApiV1BoardsBoardIdMemoryStreamGet: vi.fn(
    () => new Promise(() => {}),
  ),
}));

vi.mock("@/api/generated/organizations/organizations", () => ({
  useGetMyMembershipApiV1OrganizationsMeMemberGet: () => ({
    data: {
      status: 200,
      data: { role: "owner", all_boards_read: true, all_boards_write: true },
    },
  }),
}));

vi.mock("@/api/generated/tags/tags", () => ({
  useListTagsApiV1TagsGet: () => ({ data: undefined }),
}));

vi.mock("@/api/generated/org-custom-fields/org-custom-fields", () => ({
  useListOrgCustomFieldsApiV1OrganizationsMeCustomFieldsGet: () => ({
    data: undefined,
  }),
}));

const commentCalls = () =>
  api.listComments.mock.calls.map(
    ([boardId, taskId]) => `${boardId}/${taskId}`,
  );

// Let effects that react to the URL change run before counting requests.
const settle = async () => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
};

describe("/boards/[boardId] task comments", () => {
  beforeEach(() => {
    navigation.setDelayed(false);
    navigation.setSearch("");
    api.pageActive = false;
    api.pushTaskEvent = null;
    navigation.replace.mockClear();
    api.listComments.mockReset();
    api.createComment.mockReset();
    api.listComments.mockImplementation(async () => ({
      status: 200,
      data: { items: [] },
    }));
  });

  afterEach(() => {
    cleanup();
  });

  it("loads comments once when a task is opened from the board", async () => {
    render(<BoardDetailPage />);
    const openA = await screen.findByRole("button", { name: "open Task A" });

    fireEvent.click(openA);
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-a"),
    );
    await settle();

    expect(commentCalls()).toEqual(["board-1/task-a"]);
  });

  it("loads comments again when a different task is opened", async () => {
    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-a"),
    );
    await settle();

    fireEvent.click(screen.getByRole("button", { name: "open Task B" }));
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-b"),
    );
    await settle();

    expect(commentCalls()).toEqual(["board-1/task-a", "board-1/task-b"]);
  });

  it("loads comments once for a deep link with ?taskId=", async () => {
    navigation.setSearch("taskId=task-b");
    render(<BoardDetailPage />);

    await waitFor(() => expect(api.listComments).toHaveBeenCalled());
    await settle();

    expect(commentCalls()).toEqual(["board-1/task-b"]);
  });

  it("opens the task again when the URL moves to another task", async () => {
    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-a"),
    );
    await settle();

    // Browser back/forward to a link for another task.
    act(() => navigation.setSearch("taskId=task-b"));
    await waitFor(() => expect(api.listComments).toHaveBeenCalledTimes(2));
    await settle();

    expect(commentCalls()).toEqual(["board-1/task-a", "board-1/task-b"]);
  });

  it("keeps B selected and loads it once when the URL lags behind A → B", async () => {
    api.pageActive = true;
    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-a"),
    );
    await waitFor(() => expect(api.pushTaskEvent).not.toBeNull());
    await settle();

    // Open B while router.replace() has not committed the URL yet.
    navigation.setDelayed(true);
    fireEvent.click(screen.getByRole("button", { name: "open Task B" }));
    expect(navigation.getParams().get("taskId")).toBe("task-a");

    // A live task update re-renders the board while the URL still says A.
    await act(async () => {
      api.pushTaskEvent?.({
        type: "task.updated",
        task: {
          ...task("task-a", "Task A (edited)"),
          updated_at: "2026-12-02T00:00:00Z",
        },
      });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await screen.findByRole("button", { name: "open Task A (edited)" });
    await settle();

    // The router commits the URL change to B.
    act(() => navigation.flush());
    await waitFor(() =>
      expect(navigation.getParams().get("taskId")).toBe("task-b"),
    );
    await settle();

    expect(commentCalls()).toEqual(["board-1/task-a", "board-1/task-b"]);
    expect(
      screen.getByText("Task detail").nextElementSibling?.textContent,
    ).toBe("Task B");
  });

  it("ignores a slow comment response for a task the user has left", async () => {
    // Each request waits until the test resolves it, so A can answer after B.
    const pending = new Map<string, (items: unknown[]) => void>();
    api.listComments.mockImplementation(
      (_boardId: string, taskId: string) =>
        new Promise((resolve) => {
          pending.set(taskId, (items) =>
            resolve({ status: 200, data: { items } }),
          );
        }),
    );
    const comment = (id: string, taskId: string, message: string) => ({
      id,
      task_id: taskId,
      message,
      agent_id: null,
      created_at: "2026-12-01T00:00:00Z",
    });

    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    fireEvent.click(screen.getByRole("button", { name: "open Task B" }));
    await waitFor(() => expect(pending.has("task-b")).toBe(true));

    // B answers first, then A's late answer arrives.
    await act(async () => {
      pending.get("task-b")?.([comment("c-b", "task-b", "comment on B")]);
    });
    await screen.findByText("comment on B");
    await act(async () => {
      pending.get("task-a")?.([comment("c-a", "task-a", "comment on A")]);
    });
    await settle();

    expect(
      screen.getByText("Task detail").nextElementSibling?.textContent,
    ).toBe("Task B");
    expect(screen.getByText("comment on B")).toBeTruthy();
    expect(screen.queryByText("comment on A")).toBeNull();
  });

  it("keeps showing loading for B when A's comments answer first", async () => {
    const pending = new Map<string, (items: unknown[]) => void>();
    api.listComments.mockImplementation(
      (_boardId: string, taskId: string) =>
        new Promise((resolve) => {
          pending.set(taskId, (items) =>
            resolve({ status: 200, data: { items } }),
          );
        }),
    );

    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    fireEvent.click(screen.getByRole("button", { name: "open Task B" }));
    await waitFor(() => expect(pending.has("task-b")).toBe(true));

    await act(async () => {
      pending.get("task-a")?.([
        {
          id: "c-a",
          task_id: "task-a",
          message: "comment on A",
          agent_id: null,
          created_at: "2026-12-01T00:00:00Z",
        },
      ]);
    });
    await settle();

    expect(screen.getByText("Loading comments…")).toBeTruthy();
    expect(screen.queryByText("comment on A")).toBeNull();
  });

  it("keeps a comment posted on A out of B when B opens before it is saved", async () => {
    let finishPost: (() => void) | null = null;
    api.createComment.mockImplementation(
      (_boardId: string, taskId: string, body: { message: string }) =>
        new Promise((resolve) => {
          finishPost = () =>
            resolve({
              status: 200,
              data: {
                id: "c-new",
                task_id: taskId,
                message: body.message,
                agent_id: null,
                created_at: "2026-12-02T00:00:00Z",
              },
            });
        }),
    );

    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    await settle();
    fireEvent.click(
      screen.getByRole("button", {
        name: /^send Write a message for the assigned agent/,
      }),
    );
    expect(api.createComment).toHaveBeenCalledWith("board-1", "task-a", {
      message: "new comment",
    });

    fireEvent.click(screen.getByRole("button", { name: "open Task B" }));
    await settle();
    await act(async () => {
      finishPost?.();
    });
    await settle();

    expect(
      screen.getByText("Task detail").nextElementSibling?.textContent,
    ).toBe("Task B");
    expect(screen.queryByText("new comment")).toBeNull();
    expect(screen.getByText("No comments yet.")).toBeTruthy();
  });

  it("shows a comment posted on the open task", async () => {
    api.createComment.mockImplementation(
      async (_boardId: string, taskId: string, body: { message: string }) => ({
        status: 200,
        data: {
          id: "c-new",
          task_id: taskId,
          message: body.message,
          agent_id: null,
          created_at: "2026-12-02T00:00:00Z",
        },
      }),
    );

    render(<BoardDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "open Task A" }));
    await settle();
    fireEvent.click(
      screen.getByRole("button", {
        name: /^send Write a message for the assigned agent/,
      }),
    );

    expect(await screen.findByText("new comment")).toBeTruthy();
  });

  it("does not reopen a task closed before its URL update lands", async () => {
    api.pageActive = true;
    render(<BoardDetailPage />);
    await screen.findByRole("button", { name: "open Task A" });
    await waitFor(() => expect(api.pushTaskEvent).not.toBeNull());

    navigation.setDelayed(true);
    fireEvent.click(screen.getByRole("button", { name: "open Task A" }));
    const header = screen.getByText("Task detail").parentElement?.parentElement;
    const buttons = header?.querySelectorAll("button") ?? [];
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);

    await act(async () => {
      api.pushTaskEvent?.({
        type: "task.updated",
        task: {
          ...task("task-b", "Task B (edited)"),
          updated_at: "2026-12-02T00:00:00Z",
        },
      });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await screen.findByRole("button", { name: "open Task B (edited)" });

    // The router commits both URL changes: open A, then close.
    act(() => navigation.flush());
    await settle();

    expect(navigation.getParams().get("taskId")).toBeNull();
    expect(commentCalls()).toEqual(["board-1/task-a"]);
  });
});
