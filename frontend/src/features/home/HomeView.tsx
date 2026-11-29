import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ArrowUpRight, BookOpen, CalendarDays, Eraser, RotateCcw, Sparkles, Volume2 } from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import { Alert, Button, Card, LoadingState, StatusLabel, TextArea } from "../../components/ui";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { useDueReminders } from "../../context/DueRemindersContext";
import { usePlanWorkflowContext } from "../../context/PlanWorkflowContext";
import { useSpeechFeedback } from "../../hooks/useSpeechFeedback";
import { useVoiceRecorder, type RecordedAudioResult } from "../../hooks/useVoiceRecorder";
import { formatDateTime } from "../../i18n";
import { ActionPlan, buildPlanSpokenText } from "./ActionPlan";
import { CapabilityNotice } from "./CapabilityNotice";
import { DailyBriefingCard } from "./DailyBriefingCard";
import { useHomeText } from "./homeLabels";
import { OnboardingGuide } from "./OnboardingGuide";
import { RetrievalResultsCard } from "./RetrievalResultsCard";
import { TemplatesPanel } from "./TemplatesPanel";
import { VoiceRecorder } from "./VoiceRecorder";
import styles from "./HomeView.module.css";

const MAX_COMMAND_CHARS = 1000;
const DEVANAGARI_RE = /[\u0900-\u097F]/;

export function HomeView() {
  const {
    capabilities,
    backendStatus,
    canRecordAudio,
    canInterpretCommands,
    needsUnlock,
  } = useCapabilities();
  const { setVoiceCaptureActive } = useDueReminders();
  const {
    t,
    tx,
    uiLanguage,
    timezone,
    preferredLanguage,
    ttsEnabled,
    assistedMode,
    onboardingCompleted,
    briefingOnStartup,
    preferencesLoading,
    updatePreferences,
  } = useHomeText();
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

  const [voiceConfirmTranscript, setVoiceConfirmTranscript] = useState("");
  const [onboardingDismissedSession, setOnboardingDismissedSession] = useState(false);
  const [onboardingReplayOpen, setOnboardingReplayOpen] = useState(false);
  const [undoCancelLinked, setUndoCancelLinked] = useState(false);
  const [undoOptionNotice, setUndoOptionNotice] = useState<string | null>(null);
  const [guidedEditingInstruction, setGuidedEditingInstruction] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const instructionDraftRef = useRef<string>(instructionDraft);
  instructionDraftRef.current = instructionDraft;
  const transcribeControllerRef = useRef<AbortController | null>(null);
  const recordTargetRef = useRef<"composer" | "voice_confirm">("composer");
  const wisprCheckboxId = useId();

  useEffect(() => {
    if (needsUnlock) {
      setVoiceConfirmTranscript("");
      setPendingTranscript(null);
      setTranscriptionAlert(null);
      setFieldError(null);
      setGuidedEditingInstruction(false);
    }
  }, [needsUnlock]);

  const planKey = activePlan
    ? `${activePlan.id}:${activePlan.current_version}:${activePlan.status}`
    : null;

  const {
    isSupported: speechSupported,
    isSpeaking,
    notice: speechNotice,
    speak,
    stop: stopSpeaking,
    replay: replaySpeaking,
  } = useSpeechFeedback({
    enabled: ttsEnabled,
    preferredLanguage,
    uiLanguage,
    planKey,
    routeKey: "home",
  });

  const handleRecordingComplete = useCallback(
    async (result: RecordedAudioResult) => {
      transcribeControllerRef.current?.abort();
      const controller = new AbortController();
      transcribeControllerRef.current = controller;
      const target = recordTargetRef.current;

      setIsTranscribing(true);
      setTranscriptionAlert(null);
      setPendingTranscript(null);
      setAnnouncement(tx("extra.recordingStoppedAnnounce"));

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

          if (target === "voice_confirm") {
            setVoiceConfirmTranscript(cleanTranscript);
            setAnnouncement(cleanTranscript);
            return;
          }

          const hasExistingText = instructionDraftRef.current.trim().length > 0;

          if (hasExistingText) {
            setPendingTranscript(cleanTranscript);
            setAnnouncement(tx("extra.transcriptChoiceAnnounce"));
          } else {
            setInstructionDraft(cleanTranscript);
            setUsingWisprFlow(false);
            setTextOrigin("voice_stt");
            setFieldError(null);
            setAnnouncement(tx("extra.transcriptReviewAnnounce"));
            textareaRef.current?.focus();
          }

          if (result.stoppedAtLimit) {
            setTranscriptionAlert({
              variant: "info",
              title: t("voice.limitReachedTitle"),
              message: t("voice.limitReachedBody"),
            });
          }
          return;
        }

        if (res.status === "no_speech_detected") {
          setTranscriptionAlert({
            variant: "warning",
            title: t("voice.noSpeechTitle"),
            message: res.message || t("voice.noSpeechBody"),
          });
          setAnnouncement(tx("extra.noSpeechAnnounce"));
          return;
        }

        if (res.status === "model_loading") {
          setTranscriptionAlert({
            variant: "info",
            title: t("voice.modelLoadingTitle"),
            message: res.message,
          });
          return;
        }

        setTranscriptionAlert({
          variant: "warning",
          title: t("voice.transcriptUnavailableTitle"),
          message: res.message || tx("extra.transcriptFallbackMsg"),
        });
      } catch (err) {
        if (controller.signal.aborted) return;
        const apiErr =
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "TRANSCRIPTION_FAILED",
                message: tx("extra.transcriptErrorFallback"),
              });
        if (!apiErr.isAborted) {
          setTranscriptionAlert({
            variant: "error",
            title: t("voice.transcriptFailedTitle"),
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
    [preferredLanguage, setInstructionDraft, setTextOrigin, setUsingWisprFlow, t, tx],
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

  // Trigger optional startup briefing once per session when enabled
  useEffect(() => {
    if (
      !briefingOnStartup ||
      backendStatus !== "available" ||
      needsUnlock ||
      preferencesLoading ||
      workflow.startupBriefingAttemptedRef.current
    ) {
      return;
    }
    workflow.startupBriefingAttemptedRef.current = true;
    void workflow.fetchDailyBriefing({ timezone, language: uiLanguage }).then((briefing) => {
      if (briefing && ttsEnabled && !isMicOrSpeechCaptureActive) {
        const spoken =
          uiLanguage === "hi"
            ? briefing.summary_hi || briefing.summary
            : briefing.summary_en || briefing.summary;
        if (spoken) {
          speak(spoken);
        }
      }
    });
  }, [
    backendStatus,
    briefingOnStartup,
    isMicOrSpeechCaptureActive,
    needsUnlock,
    preferencesLoading,
    speak,
    timezone,
    ttsEnabled,
    uiLanguage,
    workflow,
  ]);

  // Announce plan version transitions politely without interrupting user typing or re-speaking on Home revisit
  useEffect(() => {
    if (!activePlan) {
      workflow.lastSpokenKeyRef.current = null;
      return;
    }
    const key = `${activePlan.id}:${activePlan.current_version}:${activePlan.status}`;
    if (workflow.lastSpokenKeyRef.current === key) return;
    workflow.lastSpokenKeyRef.current = key;

    const announcementText =
      lastInterpretResponse?.spoken_feedback || activePlan.spoken_summary;
    const ttsText = buildPlanSpokenText(
      activePlan,
      lastInterpretResponse?.spoken_feedback,
      uiLanguage,
    );
    if (announcementText) {
      setAnnouncement(announcementText);
    }
    if (ttsText && ttsEnabled && pendingMutation === null && !isMicOrSpeechCaptureActive) {
      speak(ttsText);
    }
  }, [
    activePlan,
    isMicOrSpeechCaptureActive,
    lastInterpretResponse?.spoken_feedback,
    pendingMutation,
    speak,
    ttsEnabled,
    uiLanguage,
    workflow.lastSpokenKeyRef,
  ]);

  const exampleInstructions = [
    t("home.example1"),
    t("home.example2"),
    t("home.example3"),
  ];

  const handleSelectExample = (example: string) => {
    setInstructionDraft(example);
    setTextOrigin("manual_text");
    setFieldError(null);
    workflow.dismissNotices();
    setAnnouncement(tx("extra.exampleInsertedAnnounce", { example }));
    textareaRef.current?.focus();
  };

  const handleClear = () => {
    setInstructionDraft("");
    setTextOrigin("manual_text");
    setFieldError(null);
    setAnnouncement(tx("extra.clearedAnnounce"));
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
      mode === "replace" ? tx("extra.replacedAnnounce") : tx("extra.appendedAnnounce"),
    );
    textareaRef.current?.focus();
  };

  const submitInterpretation = async (forceNewPlan: boolean) => {
    if (isMutating || isTranscribing) return;

    const trimmed = instructionDraft.trim();
    if (!trimmed) {
      setFieldError(t("home.validationEmpty"));
      textareaRef.current?.focus();
      return;
    }

    if (trimmed.length > MAX_COMMAND_CHARS) {
      setFieldError(
        t("home.validationTooLong", { max: MAX_COMMAND_CHARS, count: trimmed.length }),
      );
      textareaRef.current?.focus();
      return;
    }

    setFieldError(null);
    setDismissedUnsupported(false);
    setGuidedEditingInstruction(false);
    stopSpeaking();
    setAnnouncement(tx("extra.understandingAnnounce"));
    const response = await workflow.interpret({
      text: trimmed,
      timezone,
      forceNewPlan,
    });
    if (response) {
      if (response.plan) {
        if (instructionDraftRef.current.trim() === trimmed) {
          setInstructionDraft("");
        }
        setTextOrigin("manual_text");
      } else if (
        response.spoken_feedback &&
        !activePlan &&
        ttsEnabled &&
        !isMicOrSpeechCaptureActive
      ) {
        setAnnouncement(response.spoken_feedback);
        speak(response.spoken_feedback);
      }
    }
  };

  const handleStartRecording = (target: "composer" | "voice_confirm" = "composer") => {
    recordTargetRef.current = target;
    stopSpeaking();
    void recorder.startRecording();
  };

  const handleStartNewCommand = () => {
    stopSpeaking();
    setDismissedUnsupported(false);
    setGuidedEditingInstruction(false);
    setVoiceConfirmTranscript("");
    workflow.resetWorkflow();
    setFieldError(null);
    setAnnouncement(tx("extra.freshCommandAnnounce"));
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  };

  const handleOpenBriefing = async () => {
    stopSpeaking();
    const res = await workflow.fetchDailyBriefing({ timezone, language: uiLanguage });
    if (res && ttsEnabled && !isMicOrSpeechCaptureActive) {
      const spoken =
        uiLanguage === "hi" ? res.summary_hi || res.summary : res.summary_en || res.summary;
      if (spoken) speak(spoken);
    }
  };

  const hasPlanWorkspace = Boolean(activePlan || lastInterpretResponse);
  const isInterpreting = pendingMutation === "interpreting";
  const needsProminentCapabilityAlert =
    backendStatus !== "available" ||
    !canInterpretCommands ||
    capabilities?.stt.state === "downloading" ||
    capabilities?.stt.state === "initializing";

  const showOnboardingCard =
    onboardingReplayOpen ||
    (!onboardingCompleted &&
      !onboardingDismissedSession &&
      !preferencesLoading &&
      !needsUnlock &&
      !hasPlanWorkspace);

  const showComposerSection = !assistedMode || !hasPlanWorkspace || guidedEditingInstruction;

  return (
    <div className={styles.workspace}>
      {/* Transition between introductory voice hero and compact review-focused workspace */}
      {!hasPlanWorkspace ? (
        <>
          <section className={styles.hero} aria-labelledby="home-hero-heading">
            <h1 id="home-hero-heading" className={`display-hero ${styles.headline}`}>
              {t("home.heroTitle")}
            </h1>
            <p className={styles.lead}>{t("home.heroLead")}</p>
            <div className={styles.utilityRow}>
              <Button
                variant="secondary"
                disabled={backendStatus !== "available" || needsUnlock}
                loading={workflow.briefingLoading}
                onClick={() => void handleOpenBriefing()}
                leadingIcon={<CalendarDays size={16} />}
              >
                {tx("extra.dailyBriefingBtn")}
              </Button>
              <Button
                id="home-welcome-guide-btn"
                variant="quiet"
                onClick={() => setOnboardingReplayOpen(true)}
                leadingIcon={<BookOpen size={16} />}
              >
                {tx("extra.welcomeGuideBtn")}
              </Button>
              {assistedMode && (
                <StatusLabel variant="accent">
                  {tx("extra.guidedBannerTitle")} · {tx("extra.guidedStepOf", { step: 1 })}
                </StatusLabel>
              )}
            </div>
          </section>

          {needsProminentCapabilityAlert && <CapabilityNotice />}

          {assistedMode && (
            <Alert
              variant="info"
              title={tx("extra.guidedStep1")}
              actions={
                <Button
                  variant="secondary"
                  disabled={!speechSupported}
                  onClick={() => speak(`${tx("extra.guidedStep1")}. ${tx("extra.guidedStep1Hint")}`)}
                  leadingIcon={<Volume2 size={16} />}
                >
                  {tx("extra.guidedRepeatSpeech")}
                </Button>
              }
            >
              {tx("extra.guidedStep1Hint")}
            </Alert>
          )}

          {showComposerSection && (
            <VoiceRecorder
              canRecordAudio={canRecordAudio}
              sttDetail={capabilities?.stt.detail}
              isBrowserSupported={recorder.isBrowserSupported}
              isSecureContext={recorder.isSecureContext}
              recorderStatus={recorder.status}
              elapsedSeconds={recorder.elapsedSeconds}
              audioLevel={recorder.audioLevel}
              recorderError={recorder.errorMessage}
              isTranscribing={isTranscribing && recordTargetRef.current === "composer"}
              isInterpreting={isInterpreting}
              onStartRecording={() => handleStartRecording("composer")}
              onStopRecording={recorder.stopRecording}
              onCancelRecording={recorder.cancelRecording}
              onClearError={recorder.clearError}
            />
          )}
        </>
      ) : (
        <section className={styles.compactHeader} aria-labelledby="home-compact-heading">
          <h1 id="home-compact-heading" className={`display-section ${styles.headline}`}>
            {t("home.heroTitle")}
          </h1>
          {(!assistedMode || guidedEditingInstruction) && (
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
              isTranscribing={isTranscribing && recordTargetRef.current === "composer"}
              isInterpreting={isInterpreting}
              onStartRecording={() => handleStartRecording("composer")}
              onStopRecording={recorder.stopRecording}
              onCancelRecording={recorder.cancelRecording}
              onClearError={recorder.clearError}
            />
          )}
        </section>
      )}

      {workflow.navigationNotice && (
        <Alert
          variant="info"
          actions={
            <Button variant="quiet" onClick={workflow.dismissNotices}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {workflow.navigationNotice}
        </Alert>
      )}

      <DailyBriefingCard
        briefing={workflow.briefingData}
        loading={workflow.briefingLoading}
        error={workflow.briefingError}
        isSpeaking={isSpeaking}
        speechSupported={speechSupported}
        speechNotice={speechNotice}
        onRefresh={() => void handleOpenBriefing()}
        onSpeak={speak}
        onStopSpeaking={stopSpeaking}
        onClose={workflow.clearBriefing}
      />

      <RetrievalResultsCard
        retrieval={workflow.retrievalResult}
        onClose={workflow.clearRetrieval}
      />

      {(() => {
        const undoProposal =
          workflow.voiceAuthState?.pendingProposal?.operation_type === "undo"
            ? workflow.voiceAuthState.pendingProposal
            : null;
        const undoRejection =
          workflow.lastRouteResponse?.route_type === "undo" || undoProposal !== null
            ? workflow.voiceAuthState?.rejectedReason ?? null
            : null;
        const showUndoAlert = Boolean(
          workflow.undoPromptMessage ||
            workflow.undoCandidatesPrompt.length > 0 ||
            undoProposal ||
            undoRejection,
        );
        if (!showUndoAlert) return null;

        const hasCalendarCandidate = workflow.undoCandidatesPrompt.some(
          (cand) => cand.target_type === "calendar_event",
        );
        const isConfirmingUndoProp = pendingMutation === "confirming_proposal";
        const isRenewingUndoProp = pendingMutation === "renewing_proposal";
        const isCancellingUndoProp = pendingMutation === "cancelling_proposal";

        return (
          <Alert
            variant={
              undoRejection || undoProposal?.status === "expired" ? "warning" : "info"
            }
            title={t("undo.title")}
            actions={
              <Button
                variant="quiet"
                onClick={() => {
                  setUndoOptionNotice(null);
                  workflow.clearUndoPrompt();
                  if (undoProposal || undoRejection) {
                    workflow.clearVoiceAuthState();
                  }
                }}
              >
                {t("common.dismiss")}
              </Button>
            }
          >
            <div>{workflow.undoPromptMessage || t("undo.subtitle")}</div>
            {workflow.undoNeedsDisambiguation && workflow.undoCandidatesPrompt.length > 1 && (
              <p style={{ margin: "6px 0 0" }}>{t("undo.disambiguateHint")}</p>
            )}
            {undoRejection && (
              <p style={{ margin: "6px 0 0", fontWeight: 600 }}>{undoRejection}</p>
            )}
            {undoOptionNotice && (
              <p style={{ margin: "6px 0 0" }}>{undoOptionNotice}</p>
            )}

            {workflow.undoCandidatesPrompt.length > 0 && (
              <>
                {(hasCalendarCandidate || workflow.undoCandidatesPrompt.length === 1) && (
                  <label className={styles.undoCheckboxRow}>
                    <input
                      type="checkbox"
                      checked={undoCancelLinked}
                      disabled={isMutating}
                      onChange={(e) => {
                        const nextChecked = e.target.checked;
                        setUndoCancelLinked(nextChecked);
                        if (undoProposal && nextChecked !== undoProposal.cancel_linked_reminders) {
                          setUndoOptionNotice(t("undo.optionsChangedNotice"));
                          void workflow.cancelPendingProposal();
                        }
                      }}
                    />
                    <span>{t("undo.cancelLinkedReminders")}</span>
                  </label>
                )}

                <ul className={styles.undoCandidateList}>
                  {workflow.undoCandidatesPrompt.map((cand) => {
                    const timestamp = cand.target_scheduled_at_utc || cand.target_created_at;
                    const metaParts: string[] = [cand.target_type.replace("_", " ")];
                    if (cand.target_status) metaParts.push(cand.target_status);
                    if (typeof cand.target_revision === "number") {
                      metaParts.push(t("undo.revisionBadge", { revision: cand.target_revision }));
                    }
                    if (timestamp) {
                      metaParts.push(
                        formatDateTime(
                          timestamp,
                          uiLanguage,
                          cand.target_timezone || timezone,
                        ),
                      );
                    }
                    if (cand.linked_summary) metaParts.push(cand.linked_summary);

                    const isSelectedInProposal =
                      undoProposal?.target_record_id === cand.action_id;
                    const requiresProposalStep =
                      workflow.undoNeedsDisambiguation ||
                      workflow.undoCandidatesPrompt.length > 1 ||
                      typeof cand.target_revision === "number";

                    return (
                      <li key={cand.action_id} className={styles.undoCandidateItem}>
                        <div className={styles.undoCandidateInfo}>
                          <span className={styles.undoCandidateTitle}>
                            {cand.target_title || cand.human_title}
                          </span>
                          <span className={styles.undoCandidateMeta}>
                            {metaParts.join(" · ")}
                            {cand.target_description ? ` — ${cand.target_description}` : ""}
                          </span>
                        </div>
                        {isSelectedInProposal ? (
                          <StatusLabel variant="accent">
                            {t("undo.selectedTargetLabel")}
                          </StatusLabel>
                        ) : (
                          !undoProposal && (
                            <Button
                              variant={requiresProposalStep ? "secondary" : "destructive"}
                              loading={
                                (pendingMutation === "proposing_undo" ||
                                  pendingMutation === "undoing") &&
                                workflow.mutationTargetId === cand.action_id
                              }
                              disabled={isMutating}
                              leadingIcon={<RotateCcw size={16} />}
                              onClick={() => {
                                setUndoOptionNotice(null);
                                if (requiresProposalStep) {
                                  void workflow.proposeUndoTarget({
                                    actionId: cand.action_id,
                                    expectedTargetRevision: cand.target_revision,
                                    expectedTargetUpdatedAt: cand.target_updated_at,
                                    cancelLinkedReminders: undoCancelLinked,
                                    sourceTranscript: workflow.undoPromptMessage,
                                  });
                                } else {
                                  void workflow.performUndo({
                                    actionId: cand.action_id,
                                    expectedTargetUpdatedAt: cand.target_updated_at,
                                    cancelLinkedReminders: undoCancelLinked,
                                  });
                                }
                              }}
                            >
                              {requiresProposalStep ? t("undo.selectTargetBtn") : t("undo.button")}
                            </Button>
                          )
                        )}
                      </li>
                    );
                  })}
                </ul>
              </>
            )}

            {undoProposal && (
              <div className={styles.undoProposalCard}>
                <div className={styles.undoProposalMeta}>
                  <StatusLabel
                    variant={undoProposal.status === "expired" ? "warning" : "accent"}
                  >
                    {undoProposal.status === "expired"
                      ? t("voiceConfirm.statusExpired")
                      : t("voiceConfirm.statusPending")}
                  </StatusLabel>
                  <span>
                    {t("voiceConfirm.expiresAt", {
                      time: formatDateTime(undoProposal.expires_at_utc, uiLanguage, timezone),
                    })}
                  </span>
                </div>
                <div>
                  {uiLanguage === "hi"
                    ? undoProposal.summary_hi || undoProposal.summary_en
                    : undoProposal.summary_en || undoProposal.summary_hi}
                </div>
                <p style={{ margin: 0, fontSize: "var(--text-supporting)" }}>
                  {undoProposal.status === "expired"
                    ? t("voiceConfirm.expiredNotice")
                    : t("voiceConfirm.neverAutoExecutes")}
                </p>
                <div className={styles.undoProposalActions}>
                  <Button
                    variant="primary"
                    loading={isConfirmingUndoProp}
                    disabled={isMutating || undoProposal.status === "expired"}
                    onClick={() =>
                      void workflow.confirmPendingProposal({
                        cancel_linked_reminders: undoProposal.cancel_linked_reminders,
                      })
                    }
                  >
                    {t("voiceConfirm.confirmProposalBtn")}
                  </Button>
                  <Button
                    variant="secondary"
                    loading={isRenewingUndoProp}
                    disabled={isMutating}
                    onClick={() => void workflow.renewPendingProposal()}
                  >
                    {t("voiceConfirm.renewProposalBtn")}
                  </Button>
                  <Button
                    variant="quiet"
                    loading={isCancellingUndoProp}
                    disabled={isMutating}
                    onClick={() => void workflow.cancelPendingProposal()}
                  >
                    {t("voiceConfirm.cancelProposalBtn")}
                  </Button>
                </div>
              </div>
            )}
          </Alert>
        );
      })()}

      {workflow.undoResultNotice && !activePlan && (
        <Alert
          variant={workflow.undoResultNotice.variant === "success" ? "success" : workflow.undoResultNotice.variant}
          title={t("undo.title")}
          actions={
            <Button variant="quiet" onClick={workflow.clearUndoPrompt}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {workflow.undoResultNotice.message}
        </Alert>
      )}

      {transcriptionAlert && (
        <Alert
          variant={transcriptionAlert.variant}
          title={transcriptionAlert.title}
          actions={
            <Button variant="secondary" onClick={() => setTranscriptionAlert(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {transcriptionAlert.message}
        </Alert>
      )}

      {pendingTranscript && (
        <Alert
          variant="info"
          title={t("voice.transcriptReadyTitle")}
          actions={
            <>
              <Button variant="primary" onClick={() => handleApplyTranscript("append")}>
                {t("voice.appendTranscript")}
              </Button>
              <Button variant="secondary" onClick={() => handleApplyTranscript("replace")}>
                {t("voice.replaceTranscript")}
              </Button>
              <Button variant="secondary" onClick={() => setPendingTranscript(null)}>
                {t("voice.discardTranscript")}
              </Button>
            </>
          }
        >
          <div>{t("voice.transcriptReadyBody")}</div>
          <blockquote
            className={styles.transcriptQuote}
            lang={DEVANAGARI_RE.test(pendingTranscript) ? "hi" : undefined}
          >
            {pendingTranscript}
          </blockquote>
        </Alert>
      )}

      {/* Native editable instruction / correction box */}
      {showComposerSection && (
        <Card variant="strong" className={styles.composerCard}>
          <TextArea
            ref={textareaRef}
            label={activePlan ? t("home.correctionLabel") : t("home.instructionLabel")}
            value={instructionDraft}
            onChange={(e) => {
              const nextVal = e.target.value;
              setInstructionDraft(nextVal);
              if (nextVal.trim().length > MAX_COMMAND_CHARS) {
                setFieldError(
                  t("home.validationTooLong", {
                    max: MAX_COMMAND_CHARS,
                    count: nextVal.trim().length,
                  }),
                );
              } else if (fieldError) {
                setFieldError(null);
              }
            }}
            rows={activePlan ? 2 : 3}
            error={fieldError ?? undefined}
            placeholder={
              activePlan ? t("home.placeholderCorrection") : t("home.placeholderDefault")
            }
            helpText={
              <>
                {tx("extra.supportsLanguagesLead")} <span lang="hi">हिंदी</span>{" "}
                {tx("extra.supportsLanguagesTail")}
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
            <span>{t("home.wisprLabel")}</span>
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
                {activePlan ? t("home.updatePlan") : t("home.reviewPlan")}
              </Button>

              {activePlan && (
                <Button
                  variant="secondary"
                  disabled={!canInterpretCommands || isTranscribing || isMutating}
                  onClick={() => void submitInterpretation(true)}
                >
                  {t("home.startNewPlan")}
                </Button>
              )}

              {instructionDraft.length > 0 && (
                <Button
                  variant="quiet"
                  disabled={isMutating}
                  onClick={handleClear}
                  leadingIcon={<Eraser size={18} />}
                >
                  {t("home.clearText")}
                </Button>
              )}
            </div>
            <span className={styles.charCount}>
              {t("home.charCount", { count: instructionDraft.length, max: MAX_COMMAND_CHARS })}
            </span>
          </div>

          {activePlan && (
            <p className={styles.sessionNote}>
              {t("home.sessionNote", { version: activePlan.current_version })}
            </p>
          )}

          {isInterpreting && <LoadingState label={t("home.interpreting")} />}

          {activePlan && lastInterpretResponse?.outcome === "unsupported" && !dismissedUnsupported && (
            <Alert
              variant="warning"
              title={t("home.unsupportedTitle")}
              actions={
                <Button variant="secondary" onClick={() => setDismissedUnsupported(true)}>
                  {t("common.dismiss")}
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
                  ? t("home.policyRejectedTitle")
                  : t("home.interpretErrorTitle")
              }
              actions={
                <Button variant="quiet" onClick={workflow.dismissNotices}>
                  {t("common.dismiss")}
                </Button>
              }
            >
              <div>{workflow.error.message}</div>
              {workflow.error.recoveryHint && <div>{workflow.error.recoveryHint}</div>}
            </Alert>
          )}
        </Card>
      )}

      {!hasPlanWorkspace && (
        <>
          <section className={styles.examplesSection} aria-labelledby="examples-heading">
            <h2 id="examples-heading" className={styles.examplesHeading}>
              {t("home.examplesHeading")}
            </h2>
            <p className={styles.examplesSubtext}>{t("home.examplesSubtext")}</p>
            <div className={styles.examplesGrid}>
              {exampleInstructions.map((example) => (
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

          <TemplatesPanel
            canInvoke={canInterpretCommands && !isTranscribing}
            isMutating={isMutating}
            invokingTemplateId={
              pendingMutation === "invoking_template" ? workflow.mutationTargetId : null
            }
            onInvokeTemplate={(templateId) => {
              stopSpeaking();
              void workflow.invokeTemplate(templateId, timezone);
            }}
          />

          <OnboardingGuide
            open={showOnboardingCard}
            isReplay={onboardingReplayOpen}
            returnFocusTo={() => document.getElementById("home-welcome-guide-btn")}
            onDismiss={(markCompleted) => {
              setOnboardingDismissedSession(true);
              setOnboardingReplayOpen(false);
              if (markCompleted && !onboardingCompleted) {
                void updatePreferences({ onboarding_completed: true });
              }
            }}
          />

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
        onReplaySummary={replaySpeaking}
        onStartNewCommand={handleStartNewCommand}
        canVoiceConfirmMic={canRecordAudio && recorder.isBrowserSupported && recorder.isSecureContext}
        isVoiceConfirmRecording={
          recorder.status === "recording" && recordTargetRef.current === "voice_confirm"
        }
        isVoiceConfirmTranscribing={
          isTranscribing && recordTargetRef.current === "voice_confirm"
        }
        voiceConfirmTranscript={voiceConfirmTranscript}
        onVoiceConfirmTranscriptChange={setVoiceConfirmTranscript}
        onStartVoiceConfirmMic={() => handleStartRecording("voice_confirm")}
        onStopVoiceConfirmMic={recorder.stopRecording}
        onCancelVoiceConfirmMic={recorder.cancelRecording}
        onSubmitVoiceConfirm={(text) => {
          stopSpeaking();
          setVoiceConfirmTranscript("");
          void workflow.submitVoiceConfirmation({
            text,
            timezone,
            inputSource: usingWisprFlow ? "wispr_flow" : "voice_stt",
          });
        }}
        onGuidedBackToComposer={() => {
          setGuidedEditingInstruction(true);
          requestAnimationFrame(() => textareaRef.current?.focus());
        }}
      />

      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>
    </div>
  );
}
