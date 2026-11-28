import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Bell,
  Calendar,
  CheckSquare,
  History,
  Home,
  Menu,
  Settings,
  Users,
  X,
} from "lucide-react";
import { IconButton } from "../ui";
import { getNavConfig, NAV_ITEMS, type AppRoute } from "../../router/routes";
import styles from "./AppShell.module.css";

export interface AppShellProps {
  currentRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
  statusSlot?: ReactNode;
  authSlot?: ReactNode;
  bannerSlot?: ReactNode;
  dueReminderCount?: number;
  children: ReactNode;
}

const ROUTE_ICONS: Record<AppRoute, ReactNode> = {
  home: <Home size={20} strokeWidth={2} />,
  history: <History size={20} strokeWidth={2} />,
  contacts: <Users size={20} strokeWidth={2} />,
  calendar: <Calendar size={20} strokeWidth={2} />,
  tasks: <CheckSquare size={20} strokeWidth={2} />,
  reminders: <Bell size={20} strokeWidth={2} />,
  settings: <Settings size={20} strokeWidth={2} />,
};

const PRIMARY_NAV = NAV_ITEMS.filter((item) => item.id !== "settings");
const SETTINGS_NAV = NAV_ITEMS.find((item) => item.id === "settings")!;

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function AppShell({
  currentRoute,
  onNavigate,
  statusSlot,
  authSlot,
  bannerSlot,
  dueReminderCount = 0,
  children,
}: AppShellProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const drawerRef = useRef<HTMLDivElement>(null);
  const activeConfig = getNavConfig(currentRoute);

  useEffect(() => {
    if (!drawerOpen || typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mq = window.matchMedia("(min-width: 1024px)");
    const handleChange = () => {
      if (mq.matches) {
        setDrawerOpen(false);
      }
    };
    handleChange();
    mq.addEventListener?.("change", handleChange);
    return () => mq.removeEventListener?.("change", handleChange);
  }, [drawerOpen]);

  useEffect(() => {
    if (!drawerOpen) return;

    const drawerEl = drawerRef.current;
    if (drawerEl) {
      const firstFocusable = drawerEl.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus();
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setDrawerOpen(false);
        menuBtnRef.current?.focus();
        return;
      }

      if (event.key === "Tab" && drawerRef.current) {
        const focusable = Array.from(
          drawerRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        );
        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [drawerOpen]);

  const handleLinkClick = (
    event: React.MouseEvent<HTMLAnchorElement>,
    route: AppRoute,
    fromDrawer = false,
  ) => {
    event.preventDefault();
    onNavigate(route);
    if (fromDrawer) {
      setDrawerOpen(false);
      // Move focus to main content area when navigating from mobile drawer
      requestAnimationFrame(() => {
        document.getElementById("main-content")?.focus();
      });
    }
  };

  const renderNavItems = (fromDrawer: boolean) => (
    <nav className={styles.nav} aria-label={fromDrawer ? "Mobile navigation" : "Primary navigation"}>
      <ul className={styles.navList}>
        {PRIMARY_NAV.map((item) => {
          const isCurrent = item.id === currentRoute;
          return (
            <li key={item.id}>
              <a
                href={item.hash}
                className={[styles.navLink, isCurrent ? styles.navLinkActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                aria-current={isCurrent ? "page" : undefined}
                onClick={(e) => handleLinkClick(e, item.id, fromDrawer)}
              >
                <span aria-hidden="true">{ROUTE_ICONS[item.id]}</span>
                <span>{item.label}</span>
                {item.id === "reminders" && dueReminderCount > 0 && (
                  <span className={styles.navBadge}>
                    {dueReminderCount}
                    <span className="sr-only"> due</span>
                  </span>
                )}
              </a>
            </li>
          );
        })}
      </ul>

      <div className={styles.navFooter}>
        <ul className={styles.navList}>
          <li>
            <a
              href={SETTINGS_NAV.hash}
              className={[
                styles.navLink,
                currentRoute === SETTINGS_NAV.id ? styles.navLinkActive : "",
              ]
                .filter(Boolean)
                .join(" ")}
              aria-current={currentRoute === SETTINGS_NAV.id ? "page" : undefined}
              onClick={(e) => handleLinkClick(e, SETTINGS_NAV.id, fromDrawer)}
            >
              <span aria-hidden="true">{ROUTE_ICONS[SETTINGS_NAV.id]}</span>
              <span>{SETTINGS_NAV.label}</span>
            </a>
          </li>
        </ul>
      </div>
    </nav>
  );

  const shellRef = useRef<HTMLDivElement>(null);
  const railRef = useRef<HTMLElement>(null);
  const mainColRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (railRef.current) railRef.current.inert = drawerOpen;
    if (mainColRef.current) mainColRef.current.inert = drawerOpen;
  }, [drawerOpen]);

  return (
    <div id="autocore-app-shell" ref={shellRef} className={styles.shell}>
      <a
        href="#main-content"
        className="skip-link"
        onMouseDown={(e) => {
          // Keep WebKit from clearing focus between mousedown and synchronous main.focus() in onClick
          e.preventDefault();
        }}
        onClick={(e) => {
          e.preventDefault();
          const mainEl = document.getElementById("main-content");
          if (mainEl) {
            mainEl.focus();
            if (typeof mainEl.scrollIntoView === "function") {
              mainEl.scrollIntoView({ block: "start" });
            }
          }
        }}
      >
        Skip to main content
      </a>

      {/* Persistent Desktop Navigation Rail */}
      <aside ref={railRef} className={styles.rail} aria-label="Application navigation">
        <div className={styles.brandHeader}>
          <a
            href="#/home"
            className={styles.wordmark}
            onClick={(e) => handleLinkClick(e, "home")}
          >
            <span className={styles.wordmarkAccent} aria-hidden="true" />
            <span>AUTOCORE</span>
          </a>
          <div className={styles.tagline}>Your voice. Your control.</div>
        </div>
        {renderNavItems(false)}
      </aside>

      <div ref={mainColRef} className={styles.mainColumn}>
        {/* Mobile & Tablet Top Bar */}
        <header className={styles.mobileBar}>
          <div className={styles.mobileBrandGroup}>
            <a
              href="#/home"
              className={styles.mobileWordmark}
              onClick={(e) => handleLinkClick(e, "home")}
            >
              <span className={styles.wordmarkAccent} aria-hidden="true" />
              <span>AUTOCORE</span>
            </a>
          </div>
          <button
            ref={menuBtnRef}
            type="button"
            className={styles.menuButton}
            aria-expanded={drawerOpen}
            aria-controls="mobile-nav-drawer"
            onClick={() => setDrawerOpen(true)}
          >
            <Menu size={20} strokeWidth={2} aria-hidden="true" />
            <span>Menu</span>
          </button>
        </header>

        {/* Compact Workspace Utility Header */}
        <div className={styles.utilityHeader}>
          <div className={styles.pageHeadingGroup}>
            <span className={styles.utilityTitle}>{activeConfig.pageTitle}</span>
            <span className={styles.utilitySubtitle}>{activeConfig.description}</span>
          </div>
          {(statusSlot || authSlot) && (
            <div className={styles.utilityStatus}>
              {statusSlot}
              {authSlot}
            </div>
          )}
        </div>

        {/* Global Nonintrusive Banner Region (e.g. Due Reminders) */}
        {bannerSlot}

        {/* Main Workspace */}
        <main id="main-content" tabIndex={-1} className={styles.main}>
          {children}
        </main>
      </div>

      {/* Collapsible Mobile / Tablet Drawer */}
      {drawerOpen && (
        <div
          className={styles.drawerBackdrop}
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setDrawerOpen(false);
              menuBtnRef.current?.focus();
            }
          }}
        >
          <div
            ref={drawerRef}
            id="mobile-nav-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Navigation menu"
            className={styles.drawer}
          >
            <div className={styles.drawerHeader}>
              <span className={styles.drawerTitle}>AUTOCORE</span>
              <IconButton
                aria-label="Close navigation menu"
                variant="dark"
                icon={<X size={20} />}
                onClick={() => {
                  setDrawerOpen(false);
                  menuBtnRef.current?.focus();
                }}
              />
            </div>
            {renderNavItems(true)}
          </div>
        </div>
      )}
    </div>
  );
}
