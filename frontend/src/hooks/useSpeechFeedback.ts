import { useCallback, useEffect, useRef, useState } from "react";

const DEVANAGARI_RE = /[\u0900-\u097F]/;
const SENSITIVE_SECRET_RE =
  /\b(?:bearer\s+[a-z0-9._-]{8,}|autocore_demo_token\s*[:=]\s*\S+|api[_-]?key\s*[:=]\s*\S+)\b/i;

export interface UseSpeechFeedbackOptions {
  enabled: boolean;
  preferredLanguage?: string;
  uiLanguage?: "en" | "hi";
  planKey?: string | null;
  routeKey?: string | null;
}

export function pickVoiceForLanguage(
  voices: SpeechSynthesisVoice[],
  text: string,
  preferredLanguage?: string,
  uiLanguage?: "en" | "hi",
): { voice: SpeechSynthesisVoice | null; needsHindi: boolean; hasHindiVoice: boolean } {
  const needsHindi =
    DEVANAGARI_RE.test(text) || preferredLanguage === "hi" || uiLanguage === "hi";
  const hasHindiVoice = voices.some((v) => v.lang.toLowerCase().startsWith("hi"));

  if (voices.length === 0) {
    return { voice: null, needsHindi, hasHindiVoice: false };
  }

  if (needsHindi) {
    const hiIn = voices.find((v) => v.lang.toLowerCase() === "hi-in");
    if (hiIn) return { voice: hiIn, needsHindi, hasHindiVoice };
    const hiAny = voices.find((v) => v.lang.toLowerCase().startsWith("hi"));
    if (hiAny) return { voice: hiAny, needsHindi, hasHindiVoice };
  }

  const enIn = voices.find((v) => v.lang.toLowerCase() === "en-in");
  if (enIn) return { voice: enIn, needsHindi, hasHindiVoice };

  const enAny = voices.find((v) => v.lang.toLowerCase().startsWith("en"));
  return { voice: enAny ?? voices[0] ?? null, needsHindi, hasHindiVoice };
}

export function useSpeechFeedback({
  enabled,
  preferredLanguage,
  uiLanguage,
  planKey,
  routeKey,
}: UseSpeechFeedbackOptions) {
  const isSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof SpeechSynthesisUtterance !== "undefined";

  const [isSpeaking, setIsSpeaking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() => {
    if (!isSupported) return [];
    try {
      return window.speechSynthesis.getVoices();
    } catch {
      return [];
    }
  });
  const [voicesResolved, setVoicesResolved] = useState<boolean>(() => {
    if (!isSupported) return true;
    try {
      return window.speechSynthesis.getVoices().length > 0;
    } catch {
      return false;
    }
  });

  const activeUtteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const lastSpokenTextRef = useRef<string>("");
  const prevPlanKeyRef = useRef<string | null | undefined>(planKey);
  const prevRouteKeyRef = useRef<string | null | undefined>(routeKey);

  useEffect(() => {
    if (!isSupported) return;
    const synth = window.speechSynthesis;

    const refreshVoices = () => {
      try {
        const nextVoices = synth.getVoices();
        setVoices(nextVoices);
        setVoicesResolved(true);
      } catch {
        setVoicesResolved(true);
      }
    };

    refreshVoices();

    if (typeof synth.addEventListener === "function") {
      synth.addEventListener("voiceschanged", refreshVoices);
      return () => {
        synth.removeEventListener?.("voiceschanged", refreshVoices);
      };
    }

    const previousHandler = synth.onvoiceschanged;
    synth.onvoiceschanged = refreshVoices;
    return () => {
      if (synth.onvoiceschanged === refreshVoices) {
        synth.onvoiceschanged = previousHandler ?? null;
      }
    };
  }, [isSupported]);

  const stop = useCallback(() => {
    if (!isSupported) return;
    activeUtteranceRef.current = null;
    try {
      window.speechSynthesis.cancel();
    } catch {
      // Ignore synthesis cancel errors
    }
    setIsSpeaking(false);
  }, [isSupported]);

  const speak = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      if (SENSITIVE_SECRET_RE.test(trimmed)) {
        stop();
        setNotice("Sensitive tokens are never read aloud.");
        return;
      }

      lastSpokenTextRef.current = trimmed;

      if (!isSupported) {
        setNotice("Spoken playback is not supported in this browser. Read the summary on screen.");
        return;
      }

      setNotice(null);
      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(trimmed);
        activeUtteranceRef.current = utterance;

        const currentVoices = window.speechSynthesis.getVoices();
        if (currentVoices.length > 0) {
          setVoices(currentVoices);
          setVoicesResolved(true);
        }

        const { voice: selectedVoice, needsHindi, hasHindiVoice } = pickVoiceForLanguage(
          currentVoices,
          trimmed,
          preferredLanguage,
          uiLanguage,
        );

        if (needsHindi && currentVoices.length > 0 && !hasHindiVoice) {
          setNotice(
            "A Hindi voice is not installed on this device; using the available system voice.",
          );
        } else if (currentVoices.length === 0 && voicesResolved) {
          setNotice(
            "No speech synthesis voice is available on this device; read the summary on screen.",
          );
        }

        if (selectedVoice) {
          utterance.voice = selectedVoice;
          utterance.lang = selectedVoice.lang;
        } else {
          utterance.lang = needsHindi ? "hi-IN" : "en-IN";
        }

        utterance.onstart = () => {
          if (activeUtteranceRef.current === utterance) {
            setIsSpeaking(true);
          }
        };
        utterance.onend = () => {
          if (activeUtteranceRef.current === utterance) {
            activeUtteranceRef.current = null;
            setIsSpeaking(false);
          }
        };
        utterance.onerror = () => {
          if (activeUtteranceRef.current === utterance) {
            activeUtteranceRef.current = null;
            setIsSpeaking(false);
          }
        };

        setIsSpeaking(true);
        window.speechSynthesis.speak(utterance);
      } catch {
        activeUtteranceRef.current = null;
        setIsSpeaking(false);
        setNotice("Unable to play spoken feedback right now. Read the summary on screen.");
      }
    },
    [isSupported, preferredLanguage, stop, uiLanguage, voicesResolved],
  );

  const replay = useCallback(() => {
    if (!lastSpokenTextRef.current) return;
    speak(lastSpokenTextRef.current);
  }, [speak]);

  // Stop speaking if preference is disabled
  useEffect(() => {
    if (!enabled && activeUtteranceRef.current !== null) {
      stop();
    }
  }, [enabled, stop]);

  // Cancel active speech automatically when planKey or routeKey changes
  useEffect(() => {
    if (prevPlanKeyRef.current !== planKey) {
      prevPlanKeyRef.current = planKey;
      if (activeUtteranceRef.current !== null) {
        stop();
      }
    }
  }, [planKey, stop]);

  useEffect(() => {
    if (prevRouteKeyRef.current !== routeKey) {
      prevRouteKeyRef.current = routeKey;
      if (activeUtteranceRef.current !== null) {
        stop();
      }
    }
  }, [routeKey, stop]);

  // Cancel active speech automatically on hash navigation
  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleHashChange = () => {
      if (activeUtteranceRef.current !== null) {
        stop();
      }
    };
    window.addEventListener("hashchange", handleHashChange);
    return () => {
      window.removeEventListener("hashchange", handleHashChange);
    };
  }, [stop]);

  useEffect(() => {
    return () => {
      if (activeUtteranceRef.current !== null) {
        stop();
      }
    };
  }, [stop]);

  const voiceAvailable = isSupported && (!voicesResolved || voices.length > 0);

  return {
    isSupported,
    isSpeaking,
    voiceAvailable,
    notice,
    spokenNotice: notice,
    speak,
    stop,
    replay,
  };
}
