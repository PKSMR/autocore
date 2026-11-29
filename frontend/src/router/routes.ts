import type { TranslationKey } from "../i18n";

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
  labelKey: TranslationKey;
  hash: string;
  pageTitle: string;
  titleKey: TranslationKey;
  description: string;
  descriptionKey: TranslationKey;
}

export const NAV_ITEMS: NavItemConfig[] = [
  {
    id: "home",
    label: "Home",
    labelKey: "nav.home",
    hash: "#/home",
    pageTitle: "Home",
    titleKey: "nav.home",
    description: "Voice-first command workspace",
    descriptionKey: "nav.homeDesc",
  },
  {
    id: "history",
    label: "History",
    labelKey: "nav.history",
    hash: "#/history",
    pageTitle: "History",
    titleKey: "nav.history",
    description: "Recent plans and execution records",
    descriptionKey: "nav.historyDesc",
  },
  {
    id: "contacts",
    label: "Contacts",
    labelKey: "nav.contacts",
    hash: "#/contacts",
    pageTitle: "Contacts",
    titleKey: "nav.contacts",
    description: "Manage recipients for messages and emails",
    descriptionKey: "nav.contactsDesc",
  },
  {
    id: "calendar",
    label: "Calendar",
    labelKey: "nav.calendar",
    hash: "#/calendar",
    pageTitle: "Calendar",
    titleKey: "nav.calendar",
    description: "Local agenda and iCalendar exports",
    descriptionKey: "nav.calendarDesc",
  },
  {
    id: "tasks",
    label: "Tasks",
    labelKey: "nav.tasks",
    hash: "#/tasks",
    pageTitle: "Tasks",
    titleKey: "nav.tasks",
    description: "Pending and completed tasks",
    descriptionKey: "nav.tasksDesc",
  },
  {
    id: "reminders",
    label: "Reminders",
    labelKey: "nav.reminders",
    hash: "#/reminders",
    pageTitle: "Reminders",
    titleKey: "nav.reminders",
    description: "Due and upcoming reminders",
    descriptionKey: "nav.remindersDesc",
  },
  {
    id: "settings",
    label: "Accessibility & settings",
    labelKey: "nav.settings",
    hash: "#/settings",
    pageTitle: "Accessibility & settings",
    titleKey: "nav.settings",
    description: "Language, guided mode, text size, and data controls",
    descriptionKey: "nav.settingsDesc",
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
