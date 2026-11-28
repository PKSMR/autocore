import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ArrowUpRight, Eraser, Sparkles } from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import { Alert, Button, Card, LoadingState, TextArea } from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { useDueReminders } from "../../context/DueRemindersContext";
import { usePlanWorkflowContext } from "../../context/PlanWorkflowContext";
import { useSpeechFeedback } from "../../hooks/useSpeechFeedback";
import { useVoiceRecorder, type RecordedAudioResult } from "../../hooks/useVoiceRecorder";
import { ActionPlan } from "./ActionPlan";
import { CapabilityNotice } from "./CapabilityNotice";
import { VoiceRecorder } from "./VoiceRecorder";
import styles from "./HomeView.module.css";

const EXAMPLE_INSTRUCTIONS = [
  "Remind me to take my medicine at 8 PM.",
  "Schedule a doctor appointment tomorrow at 11 AM.",
  "Prepare a WhatsApp message for Aman.",
] as const;

const MAX_COMMAND_CHARS = 1000;
const DEVANAGARI_RE = /[\u0900-\u097F]/;

export function HomeView() {
  const { capabilities, backendStatus, canRecordAudio, canInterpretCommands } = useCapabilities();
  const { setVoiceCaptureActive } = useDueReminders();
  const { timezone, preferredLanguage, ttsEnabled } = useAccessibility();
  const workflow = usePlanWorkflowContext();

  const {
    activePlan,
    lastInterpretResponse,
    pendingMutation,
    isMutating,
    instructionDraft,
    setInstructionDraft,
    setTextOrigin,
    usingWisprFlow,
    setUsingWisprFlow,
  } = workflow;

  const [fieldError, setFieldError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [transcriptionAlert, setTranscriptionAlert] = useState<{
    variant: "info" | "warning" | "error";
    title: string;
    message: string;
  } | null>(null);
  const [pendingTranscript, setPendingTranscript] = useState<string | null>(null);
  const [dismissedUnsupported, setDismissedUnsupported] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const instructionDraftRef = useRef<string>(instructionDraft);
  instructionDraftRef.current = instructionDraft;
  const transcribeControllerRef = useRef<AbortController | null>(null);
  const wisprCheckboxId = useId();

  const {
    isSupported: speechSupported,
    isSpeaking,
    notice: speechNotice,
    speak,
    stop: stopSpeaking,
  } = useSpeechFeedback({
    enabled: ttsEnabled,
    preferredLanguage,
  });

  const handleRecordingComplete = useCallback(
    async (result: RecordedAudioResult) => {
      transcribeControllerRef.current?.abort();
      const controller = new AbortController();
      transcribeControllerRef.current = controller;

      setIsTranscribing(true);
      setTranscriptionAlert(null);
      setPendingTranscript(null);
      setAnnouncement("Recording stopped. Transcribing your audio.");

      const langHint =
        preferredLanguage === "en" || preferredLanguage === "hi" ? preferredLanguage : null;

      try {
        const res = await autoCoreApi.transcribeAudio(result.blob, {
          contentType: result.mimeType,
          languageHint: langHint,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;

        if (res.status === "transcription_successful" && res.text.trim()) {
          const cleanTranscript = res.text.trim();
          const hasExistingText = instructionDraftRef.current.trim().length > 0;

          if (hasExistingText) {
            setPendingTranscript(cleanTranscript);
            setAnnouncement("Transcription ready. Choose whether to append or replace your text.");
          } else {
            setInstructionDraft(cleanTranscript);
            setUsingWisprFlow(false);
            setTextOrigin("voice_stt");
            setFieldError(null);
            setAnnouncement("Transcription placed into the instruction box for your review.");
            textareaRef.current?.focus();
          }

          if (result.stoppedAtLimit) {
            setTranscriptionAlert({
              variant: "info",
              title: "60-second recording limit reached",
              message: "Recording stopped automatically at 60 seconds. Review your text below.",
            });
          }
          return;
        }

        if (res.status === "no_speech_detected") {
          setTranscriptionAlert({
            variant: "warning",
            title: "No speech detected",
            message: res.message || "No speech was heard. Try speaking again or type below.",
          });
          setAnnouncement("No speech detected.");
          return;
        }

        if (res.status === "model_loading") {
          setTranscriptionAlert({
            variant: "info",
            title: "Speech model is loading",
            message: res.message,
          });
          return;
        }

        setTranscriptionAlert({
          variant: "warning",
          title: "Could not transcribe audio",
          message: res.message || "Transcription unavailable. Typing and Wispr Flow still work.",
        });
      } catch (err) {
        if (controller.signal.aborted) return;
        const apiErr =
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "TRANSCRIPTION_FAILED",
                message: "Unable to transcribe audio right now. Your text is preserved.",
              });
        if (!apiErr.isAborted) {
          setTranscriptionAlert({
            variant: "error",
            title: "Transcription failed",
            message: apiErr.message,
          });
        }
      } finally {
        if (transcribeControllerRef.current === controller) {
          transcribeControllerRef.current = null;
          setIsTranscribing(false);
        }
      }
    },
    [preferredLanguage, setInstructionDraft, setTextOrigin, setUsingWisprFlow],
  );

  useEffect(() => {
    return () => {
      transcribeControllerRef.current?.abort();
    };
  }, []);

  const recorder = useVoiceRecorder({
    onRecordingComplete: (result) => {
      void handleRecordingComplete(result);
    },
  });

  const isMicOrSpeechCaptureActive =
    recorder.status === "recording" ||
    recorder.status === "requesting_permission" ||
    isTranscribing;

  useEffect(() => {
    setVoiceCaptureActive(isMicOrSpeechCaptureActive);
    return () => {
      setVoiceCaptureActive(false);
    };
  }, [isMicOrSpeechCaptureActive, setVoiceCaptureActive]);

  // Announce plan version transitions politely without interrupting user typing or re-speaking on Home revisit
  useEffect(() => {
    if (!activePlan) {
      workflow.lastSpokenKeyRef.current = null;
      return;
    }
    const key = `${activePlan.id}:${activePlan.current_version}:${activePlan.status}`;
    if (workflow.lastSpokenKeyRef.current === key) return;
    workflow.lastSpokenKeyRef.current = key;

    const feedback = lastInterpretResponse?.spoken_feedback || activePlan.spoken_summary;
    if (feedback) {
      setAnnouncement(feedback);
      if (ttsEnabled && pendingMutation === null && !isMicOrSpeechCaptureActive) {
        speak(feedback);
      }
    }
  }, [
    activePlan,
    isMicOrSpeechCaptureActive,
    lastInterpretResponse?.spoken_feedback,
    pendingMutation,
    speak,
    ttsEnabled,
    workflow.lastSpokenKeyRef,
  ]);

  const handleSelectExample = (example: string) => {
    setInstructionDraft(example);
    setTextOrigin("manual_text");
    setFieldError(null);
    workflow.dismissNotices();
    setAnnouncement(`Inserted example instruction: ${example}`);
    textareaRef.current?.focus();
  };

  const handleClear = () => {
    setInstructionDraft("");
    setTextOrigin("manual_text");
    setFieldError(null);
    setAnnouncement("Instruction cleared.");
    textareaRef.current?.focus();
  };

  const handleApplyTranscript = (mode: "append" | "replace") => {
    if (!pendingTranscript) return;
    setInstructionDraft(
      mode === "replace" || !instructionDraft.trim()
        ? pendingTranscript
        : `${instructionDraft.trimEnd()} ${pendingTranscript}`,
    );
    setUsingWisprFlow(false);
    setTextOrigin("voice_stt");
    setPendingTranscript(null);
    setFieldError(null);
    setAnnouncement(
      mode === "replace" ? "Replaced instruction with transcript." : "Appended transcript.",
    );
    textareaRef.current?.focus();
  };

  const submitInterpretation = async (forceNewPlan: boolean) => {
    if (isMutating || isTranscribing) return;

    const trimmed = instructionDraft.trim();
    if (!trimmed) {
      setFieldError("Please enter or dictate an instruction before reviewing a plan.");
      textareaRef.current?.focus();
      return;
    }

    if (trimmed.length > MAX_COMMAND_CHARS) {
      setFieldError(`Instruction must be ${MAX_COMMAND_CHARS} characters or fewer.`);
      textareaRef.current?.focus();
      return;
    }

    setFieldError(null);
    setDismissedUnsupported(false);
    stopSpeaking();
    setAnnouncement("Understanding your instruction.");
    const response = await workflow.interpret({
      text: trimmed,
      timezone,
      forceNewPlan,
    });
    if (response && response.plan) {
      if (instructionDraftRef.current.trim() === trimmed) {
        setInstructionDraft("");
      }
      setTextOrigin("manual_text");
    }
  };

  const handleStartRecording = () => {
    stopSpeaking();
    void recorder.startRecording();
  };

  const handleStartNewCommand = () => {
    stopSpeaking();
    setDismissedUnsupported(false);
    workflow.resetWorkflow();
    setFieldError(null);
    setAnnouncement("Started a fresh command.");
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  };

  const hasPlanWorkspace = Boolean(activePlan || lastInterpretResponse);
  const isInterpreting = pendingMutation === "interpreting";
  const needsProminentCapabilityAlert =
    backendStatus !== "available" ||
    !canInterpretCommands ||
    capabilities?.stt.state === "downloading" ||
    capabilities?.stt.state === "initializing";

  return (
    <div className={styles.workspace}>
      {/* Transition between introductory voice hero and compact review-focused workspace */}
      {!hasPlanWorkspace ? (
        <>
          <section className={styles.hero} aria-labelledby="home-hero-heading">
            <h1 id="home-hero-heading" className={`display-hero ${styles.headline}`}>
              YOUR VOICE. YOUR CONTROL.
            </h1>
            <p className={styles.lead}>
              Tell AutoCore what you want to do. Speak, type, or dictate with Wispr Flow, then
              review and approve every action before anything runs.
            </p>
          </section>

          {needsProminentCapabilityAlert && <CapabilityNotice />}

          <VoiceRecorder
            canRecordAudio={canRecordAudio}
            sttDetail={capabilities?.stt.detail}
            isBrowserSupported={recorder.isBrowserSupported}
            isSecureContext={recorder.isSecureContext}
            recorderStatus={recorder.status}
            elapsedSeconds={recorder.elapsedSeconds}
            audioLevel={recorder.audioLevel}
            recorderError={recorder.errorMessage}
            isTranscribing={isTranscribing}
            isInterpreting={isInterpreting}
            onStartRecording={handleStartRecording}
            onStopRecording={recorder.stopRecording}
            onCancelRecording={recorder.cancelRecording}
            onClearError={recorder.clearError}
          />
        </>
      ) : (
        <section className={styles.compactHeader} aria-labelledby="home-compact-heading">
          <h1 id="home-compact-heading" className={`display-section ${styles.headline}`}>
            YOUR VOICE. YOUR CONTROL.
          </h1>
          <VoiceRecorder
            compact
            canRecordAudio={canRecordAudio}
            sttDetail={capabilities?.stt.detail}
            isBrowserSupported={recorder.isBrowserSupported}
            isSecureContext={recorder.isSecureContext}
            recorderStatus={recorder.status}
            elapsedSeconds={recorder.elapsedSeconds}
            audioLevel={recorder.audioLevel}
            recorderError={recorder.errorMessage}
            isTranscribing={isTranscribing}
            isInterpreting={isInterpreting}
            onStartRecording={handleStartRecording}
            onStopRecording={recorder.stopRecording}
            onCancelRecording={recorder.cancelRecording}
            onClearError={recorder.clearError}
          />
        </section>
      )}

      {transcriptionAlert && (
        <Alert
          variant={transcriptionAlert.variant}
          title={transcriptionAlert.title}
          actions={
            <Button variant="secondary" onClick={() => setTranscriptionAlert(null)}>
              Dismiss
            </Button>
          }
        >
          {transcriptionAlert.message}
        </Alert>
      )}

      {pendingTranscript && (
        <Alert
          variant="info"
          title="New voice transcript ready"
          actions={
            <>
              <Button variant="primary" onClick={() => handleApplyTranscript("append")}>
                Append to current text
              </Button>
              <Button variant="secondary" onClick={() => handleApplyTranscript("replace")}>
                Replace current text
              </Button>
              <Button variant="secondary" onClick={() => setPendingTranscript(null)}>
                Discard
              </Button>
            </>
          }
        >
          <div>Your instruction box already has text. Choose what to do with this transcript:</div>
          <blockquote
            className={styles.transcriptQuote}
            lang={DEVANAGARI_RE.test(pendingTranscript) ? "hi" : undefined}
          >
            {pendingTranscript}
          </blockquote>
        </Alert>
      )}

      {/* Native editable instruction / correction box */}
      <Card variant="strong" className={styles.composerCard}>
        <TextArea
          ref={textareaRef}
          label={activePlan ? "Make a correction or give a new instruction" : "Your instruction"}
          value={instructionDraft}
          onChange={(e) => {
            const nextVal = e.target.value;
            setInstructionDraft(nextVal);
            if (nextVal.trim().length > MAX_COMMAND_CHARS) {
              setFieldError(`Instruction must be ${MAX_COMMAND_CHARS} characters or fewer (${nextVal.trim().length} entered).`);
            } else if (fieldError) {
              setFieldError(null);
            }
          }}
          rows={activePlan ? 2 : 3}
          error={fieldError ?? undefined}
          placeholder={
            activePlan
              ? "e.g. 10 nahi, 11 baje — or type a new command..."
              : "Type or dictate with Wispr Flow..."
          }
          helpText={
            <>
              Supports English, <span lang="hi">हिंदी</span> (Hindi), and Hinglish. You can type
              directly or dictate into this box with Wispr Flow. Press Enter for a new line.
            </>
          }
        />

        <label className={styles.sourceOption} htmlFor={wisprCheckboxId}>
          <input
            id={wisprCheckboxId}
            type="checkbox"
            className={styles.sourceCheckbox}
            checked={usingWisprFlow}
            onChange={(e) => setUsingWisprFlow(e.target.checked)}
          />
          <span>I am dictating with Wispr Flow (optional label)</span>
        </label>

        <div className={styles.composerFooter}>
          <div className={styles.composerActions}>
            <Button
              variant={!activePlan || instructionDraft.trim().length > 0 ? "primary" : "secondary"}
              disabled={!canInterpretCommands || isTranscribing || (isMutating && !isInterpreting)}
              loading={isInterpreting}
              onClick={() => void submitInterpretation(false)}
              leadingIcon={<Sparkles size={18} />}
            >
              {activePlan ? "Update or review plan" : "Review my plan"}
            </Button>

            {activePlan && (
              <Button
                variant="secondary"
                disabled={!canInterpretCommands || isTranscribing || isMutating}
                onClick={() => void submitInterpretation(true)}
              >
                Start as new plan
              </Button>
            )}

            {instructionDraft.length > 0 && (
              <Button
                variant="quiet"
                disabled={isMutating}
                onClick={handleClear}
                leadingIcon={<Eraser size={18} />}
              >
                Clear text
              </Button>
            )}
          </div>
          <span className={styles.charCount}>
            {instructionDraft.length} / {MAX_COMMAND_CHARS} chars
          </span>
        </div>

        {activePlan && (
          <p className={styles.sessionNote}>
            Active plan session (v{activePlan.current_version}). Corrections like “10 nahi, 11
            baje” update this plan and linked actions; “Start as new plan” begins a fresh plan.
          </p>
        )}

        {isInterpreting && <LoadingState label="Understanding your instruction..." />}

        {activePlan && lastInterpretResponse?.outcome === "unsupported" && !dismissedUnsupported && (
          <Alert
            variant="warning"
            title="Request not supported"
            actions={
              <Button variant="secondary" onClick={() => setDismissedUnsupported(true)}>
                Dismiss
              </Button>
            }
          >
            {lastInterpretResponse.message}
          </Alert>
        )}

        {workflow.error && (!activePlan || workflow.lastErrorOrigin === "interpret") && (
          <Alert
            variant={workflow.error.isPolicyRejected ? "error" : "warning"}
            title={
              workflow.error.isPolicyRejected
                ? "Instruction not permitted"
                : "Could not interpret instruction"
            }
            actions={
              <Button variant="quiet" onClick={workflow.dismissNotices}>
                Dismiss
              </Button>
            }
          >
            <div>{workflow.error.message}</div>
            {workflow.error.recoveryHint && <div>{workflow.error.recoveryHint}</div>}
          </Alert>
        )}
      </Card>

      {!hasPlanWorkspace && (
        <>
          <section className={styles.examplesSection} aria-labelledby="examples-heading">
            <h2 id="examples-heading" className={styles.examplesHeading}>
              Example instructions
            </h2>
            <p className={styles.examplesSubtext}>
              Select an example to place it in the instruction box for editing. Selecting an
              example never submits or runs an action.
            </p>
            <div className={styles.examplesGrid}>
              {EXAMPLE_INSTRUCTIONS.map((example) => (
                <button
                  key={example}
                  type="button"
                  className={styles.exampleButton}
                  onClick={() => handleSelectExample(example)}
                >
                  <span>{example}</span>
                  <ArrowUpRight size={18} className={styles.exampleIcon} aria-hidden="true" />
                </button>
              ))}
            </div>
          </section>

          {!needsProminentCapabilityAlert && <CapabilityNotice />}
        </>
      )}

      {/* Full action orchestration workspace */}
      <ActionPlan
        workflow={workflow}
        isSpeaking={isSpeaking}
        speechSupported={speechSupported}
        speechNotice={speechNotice}
        onSpeakSummary={speak}
        onStopSpeaking={stopSpeaking}
        onStartNewCommand={handleStartNewCommand}
      />

      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>
    </div>
  );
}
