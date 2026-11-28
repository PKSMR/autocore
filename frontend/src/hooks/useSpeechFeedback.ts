import { useCallback, useEffect, useRef, useState } from "react";

const DEVANAGARI_RE = /[\u0900-\u097F]/;

export interface UseSpeechFeedbackOptions {
  enabled: boolean;
  preferredLanguage?: string;
}

function pickVoice(
  voices: SpeechSynthesisVoice[],
  text: string,
  preferredLanguage?: string,
): SpeechSynthesisVoice | null {
  if (voices.length === 0) return null;

  const needsHindi = DEVANAGARI_RE.test(text) || preferredLanguage === "hi";
  if (needsHindi) {
    const hiVoice = voices.find((v) => v.lang.toLowerCase().startsWith("hi"));
    if (hiVoice) return hiVoice;
  }

  const enIn = voices.find((v) => v.lang.toLowerCase() === "en-in");
  if (enIn) return enIn;

  const enAny = voices.find((v) => v.lang.toLowerCase().startsWith("en"));
  return enAny ?? voices[0] ?? null;
}

export function useSpeechFeedback({ enabled, preferredLanguage }: UseSpeechFeedbackOptions) {
  const isSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof SpeechSynthesisUtterance !== "undefined";

  const [isSpeaking, setIsSpeaking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const activeUtteranceRef = useRef<SpeechSynthesisUtterance | null>(null);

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
      if (!isSupported) {
        setNotice("Spoken playback is not supported in this browser. Read the summary on screen.");
        return;
      }

      setNotice(null);
      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(trimmed);
        activeUtteranceRef.current = utterance;
        const voices = window.speechSynthesis.getVoices();
        const selectedVoice = pickVoice(voices, trimmed, preferredLanguage);

        if (DEVANAGARI_RE.test(trimmed) && !voices.some((v) => v.lang.toLowerCase().startsWith("hi"))) {
          setNotice("A Hindi voice is not installed on this device; using the default system voice.");
        }

        if (selectedVoice) {
          utterance.voice = selectedVoice;
          utterance.lang = selectedVoice.lang;
        } else {
          utterance.lang = DEVANAGARI_RE.test(trimmed) ? "hi-IN" : "en-IN";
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
    [isSupported, preferredLanguage],
  );

  // Stop speaking if preference is disabled or this hook's speech is active on unmount
  useEffect(() => {
    if (!enabled && activeUtteranceRef.current !== null) {
      stop();
    }
  }, [enabled, stop]);

  useEffect(() => {
    return () => {
      if (activeUtteranceRef.current !== null) {
        stop();
      }
    };
  }, [stop]);

  return {
    isSupported,
    isSpeaking,
    notice,
    speak,
    stop,
  };
}
