export type AppRoute =
  | "home"
  | "history"
  | "contacts"
  | "calendar"
  | "tasks"
  | "reminders"
  | "settings";

export interface NavItemConfig {
  id: AppRoute;
  label: string;
  hash: string;
  pageTitle: string;
  description: string;
}

export const NAV_ITEMS: NavItemConfig[] = [
  {
    id: "home",
    label: "Home",
    hash: "#/home",
    pageTitle: "Home",
    description: "Voice-first command workspace",
  },
  {
    id: "history",
    label: "History",
    hash: "#/history",
    pageTitle: "History",
    description: "Recent plans and execution records",
  },
  {
    id: "contacts",
    label: "Contacts",
    hash: "#/contacts",
    pageTitle: "Contacts",
    description: "Manage recipients for messages and emails",
  },
  {
    id: "calendar",
    label: "Calendar",
    hash: "#/calendar",
    pageTitle: "Calendar",
    description: "Local agenda and iCalendar exports",
  },
  {
    id: "tasks",
    label: "Tasks",
    hash: "#/tasks",
    pageTitle: "Tasks",
    description: "Pending and completed tasks",
  },
  {
    id: "reminders",
    label: "Reminders",
    hash: "#/reminders",
    pageTitle: "Reminders",
    description: "Due and upcoming reminders",
  },
  {
    id: "settings",
    label: "Accessibility & settings",
    hash: "#/settings",
    pageTitle: "Accessibility & settings",
    description: "Text size, spoken feedback, and motion controls",
  },
];

const ROUTE_SET = new Set<string>(NAV_ITEMS.map((item) => item.id));

export function parseHashToRoute(hash: string): AppRoute {
  const cleaned = hash.replace(/^#\/?/, "").split("?")[0].trim().toLowerCase();
  if (!cleaned) return "home";
  if (ROUTE_SET.has(cleaned)) return cleaned as AppRoute;
  return "home";
}

export function getNavConfig(route: AppRoute): NavItemConfig {
  return NAV_ITEMS.find((item) => item.id === route) ?? NAV_ITEMS[0];
}
