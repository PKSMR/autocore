import { useCallback, useEffect, useRef, useState } from "react";
import { Download, LogOut, RefreshCw } from "lucide-react";
import { DemoAuthPrompt } from "./components/auth";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppShell } from "./components/layout/AppShell";
import shellStyles from "./components/layout/AppShell.module.css";
import { DueReminderBanner } from "./components/layout/DueReminderBanner";
import { Alert, Button, StatusLabel } from "./components/ui";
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
import { usePwaInstall } from "./swRegister";

function HeaderAvailabilityStatus() {
  const { backendStatus, canRecordAudio, canInterpretCommands, needsUnlock } = useCapabilities();
  const { t } = useAccessibility();

  if (needsUnlock) {
    return <StatusLabel variant="warning">{t("status.demoLocked")}</StatusLabel>;
  }
  if (backendStatus === "checking") {
    return <StatusLabel variant="neutral">{t("status.checkingBackend")}</StatusLabel>;
  }
  if (backendStatus === "unavailable") {
    return <StatusLabel variant="error">{t("status.backendUnavailable")}</StatusLabel>;
  }
  if (canRecordAudio) {
    return <StatusLabel variant="success">{t("status.voiceAndTypingReady")}</StatusLabel>;
  }
  if (canInterpretCommands) {
    return <StatusLabel variant="accent">{t("status.typingAndDictationReady")}</StatusLabel>;
  }
  return <StatusLabel variant="warning">{t("status.interpreterUnavailable")}</StatusLabel>;
}

function HeaderAuthActions() {
  const { authRequired, authenticated, logoutDemoSession } = useCapabilities();
  const { t } = useAccessibility();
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
      {t("auth.signOut")}
    </Button>
  );
}

function AppContent() {
  const [route, setRoute] = useState<AppRoute>(() =>
    typeof window !== "undefined" ? parseHashToRoute(window.location.hash) : "home",
  );
  const [authEpoch, setAuthEpoch] = useState(0);
  const [routeAnnouncement, setRouteAnnouncement] = useState("");
  const [installingPwa, setInstallingPwa] = useState(false);

  const { dueReminders } = useDueReminders();
  const { authRequired, authenticated } = useCapabilities();
  const { refreshPreferences, uiLanguage, t } = useAccessibility();
  const { canInstall, isInstalled, isOffline, updateAvailable, promptInstall, applyUpdate } =
    usePwaInstall();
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
    const localizedRouteTitle = t(config.titleKey);
    document.title = `${localizedRouteTitle} | ${t("app.name")}`;
    if (prevRouteRef.current !== route) {
      prevRouteRef.current = route;
      setRouteAnnouncement(t("route.navigatingNotice", { target: t(config.labelKey) }));
      requestAnimationFrame(() => {
        document.getElementById("main-content")?.focus();
      });
    }
  }, [route, uiLanguage, t]);

  const navigate = useCallback((nextRoute: AppRoute) => {
    const targetHash = `#/${nextRoute}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    } else {
      setRoute(nextRoute);
    }
  }, []);

  const goHome = useCallback(() => navigate("home"), [navigate]);

  const handleInstallPwa = useCallback(() => {
    if (installingPwa) return;
    setInstallingPwa(true);
    void promptInstall().finally(() => setInstallingPwa(false));
  }, [installingPwa, promptInstall]);

  const handleApplySwUpdate = useCallback(() => {
    const applied = applyUpdate();
    if (applied && typeof window !== "undefined") {
      window.location.reload();
    }
  }, [applyUpdate]);

  const pwaSlot =
    canInstall && !isInstalled ? (
      <Button
        variant="secondary"
        aria-disabled={installingPwa || undefined}
        leadingIcon={<Download size={16} />}
        onClick={handleInstallPwa}
      >
        {t("pwa.installButton")}
      </Button>
    ) : null;

  const pwaBannerSlot =
    updateAvailable || isOffline ? (
      <div className={shellStyles.pwaBannerRegion}>
        {updateAvailable && (
          <Alert
            variant="info"
            title={t("pwa.updateAvailable")}
            actions={
              <Button
                variant="primary"
                leadingIcon={<RefreshCw size={16} />}
                onClick={handleApplySwUpdate}
              >
                {t("pwa.reloadToUpdate")}
              </Button>
            }
          >
            {t("pwa.reloadToUpdate")}
          </Alert>
        )}
        {isOffline && (
          <Alert variant="warning" title={t("status.backendUnavailable")}>
            {t("pwa.offlineNotice")}
          </Alert>
        )}
      </div>
    ) : null;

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
        pwaSlot={pwaSlot}
        authSlot={<HeaderAuthActions />}
        pwaBannerSlot={pwaBannerSlot}
        dueReminderCount={dueReminders.length}
        bannerSlot={<DueReminderBanner onOpenReminders={() => navigate("reminders")} />}
      >
        {renderRoute()}
      </AppShell>
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {routeAnnouncement}
      </div>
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
