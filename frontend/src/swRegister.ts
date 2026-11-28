import { useEffect, useState } from "react";

export interface BeforeInstallPromptEvent extends Event {
  readonly platforms?: string[];
  readonly userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
  prompt: () => Promise<void>;
}

interface NavigatorWithInstall extends Navigator {
  install?: () => Promise<unknown>;
  standalone?: boolean;
}

export interface PwaState {
  canInstall: boolean;
  isInstalled: boolean;
  isOffline: boolean;
  updateAvailable: boolean;
  swRegistered: boolean;
  installMethod: "beforeinstallprompt" | "navigator_install" | null;
}

type Listener = (state: PwaState) => void;

let deferredPrompt: BeforeInstallPromptEvent | null = null;
let waitingWorker: ServiceWorker | null = null;
let initializedListeners = false;
const listeners = new Set<Listener>();

function detectStandalone(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator as NavigatorWithInstall;
  const mediaMatch =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(display-mode: standalone)").matches;
  return Boolean(mediaMatch || nav.standalone === true);
}

function hasNativeNavigatorInstall(): boolean {
  if (typeof navigator === "undefined") return false;
  return typeof (navigator as NavigatorWithInstall).install === "function";
}

function detectOffline(): boolean {
  if (typeof navigator === "undefined" || typeof navigator.onLine !== "boolean") return false;
  return !navigator.onLine;
}

let state: PwaState = {
  canInstall: false,
  isInstalled: detectStandalone(),
  isOffline: detectOffline(),
  updateAvailable: false,
  swRegistered: false,
  installMethod: null,
};

function emit(patch: Partial<PwaState>): void {
  state = { ...state, ...patch };
  for (const listener of listeners) {
    try {
      listener(state);
    } catch {
      // Isolate subscriber errors
    }
  }
}

export function getPwaState(): PwaState {
  return state;
}

export function subscribePwaState(listener: Listener): () => void {
  ensureWindowListeners();
  listeners.add(listener);
  listener(state);
  return () => {
    listeners.delete(listener);
  };
}

function handleBeforeInstallPrompt(event: Event): void {
  event.preventDefault();
  deferredPrompt = event as BeforeInstallPromptEvent;
  emit({
    canInstall: !state.isInstalled,
    installMethod: "beforeinstallprompt",
  });
}

function handleAppInstalled(): void {
  deferredPrompt = null;
  emit({
    canInstall: false,
    isInstalled: true,
    installMethod: null,
  });
}

function handleOnline(): void {
  emit({ isOffline: false });
}

function handleOffline(): void {
  emit({ isOffline: true });
}

export function ensureWindowListeners(): void {
  if (initializedListeners || typeof window === "undefined") return;
  initializedListeners = true;

  window.addEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
  window.addEventListener("appinstalled", handleAppInstalled);
  window.addEventListener("online", handleOnline);
  window.addEventListener("offline", handleOffline);

  const standalone = detectStandalone();
  const navInstall = !standalone && hasNativeNavigatorInstall();
  if (navInstall && !deferredPrompt) {
    emit({
      isInstalled: standalone,
      canInstall: true,
      installMethod: "navigator_install",
      isOffline: detectOffline(),
    });
  }
}

export async function promptPwaInstall(): Promise<"accepted" | "dismissed" | "unavailable"> {
  if (state.isInstalled) return "unavailable";

  // Capture and immediately clear single-use beforeinstallprompt reference before awaiting userChoice
  const promptEvent = deferredPrompt;
  deferredPrompt = null;

  if (promptEvent && typeof promptEvent.prompt === "function") {
    emit({
      canInstall: hasNativeNavigatorInstall(),
      installMethod: hasNativeNavigatorInstall() ? "navigator_install" : null,
    });
    try {
      await promptEvent.prompt();
      const choice = await promptEvent.userChoice;
      if (choice.outcome === "accepted") {
        emit({ canInstall: false, isInstalled: true, installMethod: null });
      }
      return choice.outcome;
    } catch {
      return "dismissed";
    }
  }

  const nav = typeof navigator !== "undefined" ? (navigator as NavigatorWithInstall) : null;
  if (nav && typeof nav.install === "function") {
    try {
      await nav.install();
      emit({ canInstall: false, isInstalled: true, installMethod: null });
      return "accepted";
    } catch {
      return "dismissed";
    }
  }

  return "unavailable";
}

export async function registerServiceWorker(options?: {
  force?: boolean;
}): Promise<ServiceWorkerRegistration | null> {
  ensureWindowListeners();
  if (typeof window === "undefined" || typeof navigator === "undefined") return null;
  if (!("serviceWorker" in navigator)) return null;

  const isProd = Boolean((import.meta as { env?: { PROD?: boolean } }).env?.PROD);
  if (!isProd && !options?.force) {
    return null;
  }

  try {
    const registration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    emit({ swRegistered: true });

    if (registration.waiting) {
      waitingWorker = registration.waiting;
      emit({ updateAvailable: true });
    }

    registration.addEventListener("updatefound", () => {
      const installing = registration.installing;
      if (!installing) return;
      installing.addEventListener("statechange", () => {
        if (installing.state === "installed" && navigator.serviceWorker.controller) {
          waitingWorker = registration.waiting ?? installing;
          emit({ updateAvailable: true });
        }
      });
    });

    return registration;
  } catch {
    emit({ swRegistered: false });
    return null;
  }
}

export function applySwUpdate(): boolean {
  if (!waitingWorker) return false;
  waitingWorker.postMessage({ type: "SKIP_WAITING" });
  waitingWorker = null;
  emit({ updateAvailable: false });
  return true;
}

export function resetPwaStateForTests(): void {
  if (typeof window !== "undefined" && initializedListeners) {
    window.removeEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
    window.removeEventListener("appinstalled", handleAppInstalled);
    window.removeEventListener("online", handleOnline);
    window.removeEventListener("offline", handleOffline);
  }
  initializedListeners = false;
  deferredPrompt = null;
  waitingWorker = null;
  state = {
    canInstall: false,
    isInstalled: detectStandalone(),
    isOffline: detectOffline(),
    updateAvailable: false,
    swRegistered: false,
    installMethod: null,
  };
}

export function usePwaInstall() {
  const [pwaState, setPwaState] = useState<PwaState>(() => {
    ensureWindowListeners();
    return getPwaState();
  });

  useEffect(() => {
    return subscribePwaState(setPwaState);
  }, []);

  return {
    ...pwaState,
    promptInstall: promptPwaInstall,
    applyUpdate: applySwUpdate,
  };
}
