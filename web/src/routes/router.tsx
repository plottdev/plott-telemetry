import {
  createRootRoute,
  createRoute,
  createRouter,
  type RouterHistory,
} from "@tanstack/react-router";
import { Dashboard, Placeholder } from "./Dashboard";
import { Login } from "./Login";
import { validateDays } from "./period";

const root = createRootRoute({
  validateSearch: (search: Record<string, unknown>) => ({
    days: validateDays(search.days),
  }),
});

const dashboard = createRoute({
  getParentRoute: () => root,
  id: "dashboard",
  component: Dashboard,
});

const overview = createRoute({
  getParentRoute: () => dashboard,
  path: "/",
  component: () => <Placeholder title="Overview" />,
});

const tools = createRoute({
  getParentRoute: () => dashboard,
  path: "/tools",
  component: () => <Placeholder title="MCP Tools" />,
});

const commands = createRoute({
  getParentRoute: () => dashboard,
  path: "/commands",
  component: () => <Placeholder title="CLI Commands" />,
});

const environment = createRoute({
  getParentRoute: () => dashboard,
  path: "/environment",
  component: () => <Placeholder title="Environment" />,
});

const ingest = createRoute({
  getParentRoute: () => dashboard,
  path: "/ingest",
  component: () => <Placeholder title="Ingest Health" />,
});

const login = createRoute({
  getParentRoute: () => root,
  path: "/login",
  component: Login,
});

const routeTree = root.addChildren([
  dashboard.addChildren([overview, tools, commands, environment, ingest]),
  login,
]);

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, history });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}
