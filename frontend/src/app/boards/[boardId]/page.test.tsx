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
  return {
    replace: vi.fn((url: string) => {
      const query = url.includes("?") ? url.slice(url.indexOf("?") + 1) : "";
      setSearch(query);
    }),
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
  // Keeps the live SSE streams off; they are not part of this test.
  usePageActive: () => false,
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
  BoardChatComposer: () => null,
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
  createTaskCommentApiV1BoardsBoardIdTasksTaskIdCommentsPost: vi.fn(),
  deleteTaskApiV1BoardsBoardIdTasksTaskIdDelete: vi.fn(),
  streamTasksApiV1BoardsBoardIdTasksStreamGet: vi.fn(),
  updateTaskApiV1BoardsBoardIdTasksTaskIdPatch: vi.fn(),
}));

vi.mock("@/api/generated/agents/agents", () => ({
  streamAgentsApiV1AgentsStreamGet: vi.fn(),
}));

vi.mock("@/api/generated/approvals/approvals", () => ({
  streamApprovalsApiV1BoardsBoardIdApprovalsStreamGet: vi.fn(),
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
  streamBoardMemoryApiV1BoardsBoardIdMemoryStreamGet: vi.fn(),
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
    navigation.setSearch("");
    navigation.replace.mockClear();
    api.listComments.mockReset();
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
});
