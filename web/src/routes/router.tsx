import {
  createRootRoute,
  createRoute,
  createRouter,
  lazyRouteComponent,
  type RouterHistory,
} from "@tanstack/react-router";
import { Dashboard } from "./Dashboard";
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
  component: lazyRouteComponent(() => import("./Overview"), "Overview"),
});

const tools = createRoute({
  getParentRoute: () => dashboard,
  path: "/tools",
  component: lazyRouteComponent(() => import("./Tools"), "Tools"),
});

const commands = createRoute({
  getParentRoute: () => dashboard,
  path: "/commands",
  component: lazyRouteComponent(() => import("./Commands"), "Commands"),
});

const environment = createRoute({
  getParentRoute: () => dashboard,
  path: "/environment",
  component: lazyRouteComponent(() => import("./Environment"), "Environment"),
});

const ingest = createRoute({
  getParentRoute: () => dashboard,
  path: "/ingest",
  component: lazyRouteComponent(() => import("./Ingest"), "Ingest"),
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
