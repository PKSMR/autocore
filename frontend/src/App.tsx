import { useCallback, useEffect, useRef, useState } from "react";
import { LogOut } from "lucide-react";
import { DemoAuthPrompt } from "./components/auth";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppShell } from "./components/layout/AppShell";
import { DueReminderBanner } from "./components/layout/DueReminderBanner";
import { Button, StatusLabel } from "./components/ui";
import { AccessibilityProvider, useAccessibility } from "./context/AccessibilityContext";
import { CapabilitiesProvider, useCapabilities } from "./context/CapabilitiesContext";
import { DueRemindersProvider, useDueReminders } from "./context/DueRemindersContext";
import { PlanWorkflowProvider, usePlanWorkflowContext } from "./context/PlanWorkflowContext";
import { HomeView } from "./features/home/HomeView";
import { CalendarView } from "./features/routes/CalendarView";
import { ContactsView } from "./features/routes/ContactsView";
import { HistoryView } from "./features/routes/HistoryView";
import { RemindersView } from "./features/routes/RemindersView";
import { TasksView } from "./features/routes/TasksView";
import { SettingsView } from "./features/settings/SettingsView";
import { getNavConfig, parseHashToRoute, type AppRoute } from "./router/routes";

function HeaderAvailabilityStatus() {
  const { backendStatus, canRecordAudio, canInterpretCommands, needsUnlock } = useCapabilities();

  if (needsUnlock) {
    return <StatusLabel variant="warning">Demo access locked</StatusLabel>;
  }
  if (backendStatus === "checking") {
    return <StatusLabel variant="neutral">Checking backend…</StatusLabel>;
  }
  if (backendStatus === "unavailable") {
    return <StatusLabel variant="error">Backend unavailable</StatusLabel>;
  }
  if (canRecordAudio) {
    return <StatusLabel variant="success">Voice &amp; typing ready</StatusLabel>;
  }
  if (canInterpretCommands) {
    return <StatusLabel variant="accent">Typing &amp; dictation ready</StatusLabel>;
  }
  return <StatusLabel variant="warning">Interpreter unavailable</StatusLabel>;
}

function HeaderAuthActions() {
  const { authRequired, authenticated, logoutDemoSession } = useCapabilities();
  const [signingOut, setSigningOut] = useState(false);

  if (!authRequired || !authenticated) {
    return null;
  }

  return (
    <Button
      variant="quiet"
      loading={signingOut}
      leadingIcon={<LogOut size={16} />}
      onClick={() => {
        setSigningOut(true);
        void logoutDemoSession().finally(() => setSigningOut(false));
      }}
    >
      Sign out
    </Button>
  );
}

function AppContent() {
  const [route, setRoute] = useState<AppRoute>(() =>
    typeof window !== "undefined" ? parseHashToRoute(window.location.hash) : "home",
  );
  const [authEpoch, setAuthEpoch] = useState(0);
  const { dueReminders } = useDueReminders();
  const { authRequired, authenticated } = useCapabilities();
  const { refreshPreferences } = useAccessibility();
  const workflow = usePlanWorkflowContext();
  const prevRouteRef = useRef<AppRoute>(route);
  const prevAuthUnlockedRef = useRef<boolean>(!authRequired || authenticated);

  useEffect(() => {
    const isUnlocked = !authRequired || authenticated;
    if (isUnlocked && !prevAuthUnlockedRef.current) {
      setAuthEpoch((epoch) => epoch + 1);
      void refreshPreferences();
    }
    prevAuthUnlockedRef.current = isUnlocked;
  }, [authRequired, authenticated, refreshPreferences]);

  useEffect(() => {
    const syncFromHash = () => {
      if (window.location.hash === "#main-content") {
        return;
      }
      setRoute(parseHashToRoute(window.location.hash));
    };

    if (!window.location.hash) {
      window.history.replaceState(null, "", "#/home");
    }

    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  useEffect(() => {
    const config = getNavConfig(route);
    document.title = `AutoCore — ${config.pageTitle}`;
    if (prevRouteRef.current !== route) {
      prevRouteRef.current = route;
      requestAnimationFrame(() => {
        document.getElementById("main-content")?.focus();
      });
    }
  }, [route]);

  const navigate = useCallback((nextRoute: AppRoute) => {
    const targetHash = `#/${nextRoute}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    } else {
      setRoute(nextRoute);
    }
  }, []);

  const goHome = useCallback(() => navigate("home"), [navigate]);

  const renderRoute = () => {
    switch (route) {
      case "home":
        return <HomeView key={`home-${authEpoch}`} />;
      case "history":
        return (
          <HistoryView
            key={`history-${authEpoch}`}
            onBackHome={goHome}
            hasActivePlan={Boolean(workflow.activePlan)}
            onHistoryCleared={workflow.resetWorkflow}
          />
        );
      case "contacts":
        return <ContactsView key={`contacts-${authEpoch}`} onBackHome={goHome} />;
      case "calendar":
        return <CalendarView key={`calendar-${authEpoch}`} onBackHome={goHome} />;
      case "tasks":
        return <TasksView key={`tasks-${authEpoch}`} onBackHome={goHome} />;
      case "reminders":
        return <RemindersView key={`reminders-${authEpoch}`} onBackHome={goHome} />;
      case "settings":
        return <SettingsView key={`settings-${authEpoch}`} onBackHome={goHome} />;
    }
  };

  return (
    <>
      <AppShell
        currentRoute={route}
        onNavigate={navigate}
        statusSlot={<HeaderAvailabilityStatus />}
        authSlot={<HeaderAuthActions />}
        dueReminderCount={dueReminders.length}
        bannerSlot={<DueReminderBanner onOpenReminders={() => navigate("reminders")} />}
      >
        {renderRoute()}
      </AppShell>
      <DemoAuthPrompt />
    </>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <CapabilitiesProvider>
        <AccessibilityProvider>
          <DueRemindersProvider>
            <PlanWorkflowProvider>
              <AppContent />
            </PlanWorkflowProvider>
          </DueRemindersProvider>
        </AccessibilityProvider>
      </CapabilitiesProvider>
    </ErrorBoundary>
  );
}

export default App;
