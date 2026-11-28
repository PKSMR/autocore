import { useId } from "react";
import { Mic, MicOff, Square, X } from "lucide-react";
import { Alert, Button, LoadingState } from "../../components/ui";
import { MAX_RECORDING_SECONDS, type RecorderStatus } from "../../hooks/useVoiceRecorder";
import { useHomeText } from "./homeLabels";
import styles from "./VoiceRecorder.module.css";

export interface VoiceRecorderProps {
  compact?: boolean;
  canRecordAudio: boolean;
  sttDetail?: string;
  isBrowserSupported: boolean;
  isSecureContext: boolean;
  recorderStatus: RecorderStatus;
  elapsedSeconds: number;
  audioLevel: number;
  recorderError: string | null;
  isTranscribing: boolean;
  isInterpreting: boolean;
  onStartRecording: () => void;
  onStopRecording: () => void;
  onCancelRecording: () => void;
  onClearError: () => void;
}

function formatSeconds(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function VoiceRecorder({
  compact = false,
  canRecordAudio,
  sttDetail,
  isBrowserSupported,
  isSecureContext,
  recorderStatus,
  elapsedSeconds,
  audioLevel,
  recorderError,
  isTranscribing,
  isInterpreting,
  onStartRecording,
  onStopRecording,
  onCancelRecording,
  onClearError,
}: VoiceRecorderProps) {
  const { t, tx } = useHomeText();
  const noteId = useId();
  const isRecording = recorderStatus === "recording";
  const isRequesting = recorderStatus === "requesting_permission";
  const micDisabled =
    !canRecordAudio ||
    !isBrowserSupported ||
    !isSecureContext ||
    isTranscribing ||
    isInterpreting ||
    isRequesting;

  const getStatusLabel = () => {
    if (isRecording) return tx("extra.listening");
    if (isRequesting) return tx("extra.micWaiting");
    if (isTranscribing) return t("voice.transcribing");
    if (!isBrowserSupported) return tx("extra.micUnsupportedBrowser");
    if (!isSecureContext) return tx("extra.micRequiresHttps");
    if (!canRecordAudio) return t("voice.unavailable");
    return compact ? tx("extra.speakCorrection") : t("voice.startSpeaking");
  };

  const getHintText = () => {
    if (isRecording) {
      return tx("extra.recordingHint");
    }
    if (!isBrowserSupported) {
      return tx("extra.unsupportedBrowserHint");
    }
    if (!isSecureContext) {
      return tx("extra.insecureContextHint");
    }
    if (!canRecordAudio) {
      return sttDetail || tx("extra.sttUnavailableHint");
    }
    return (
      <>
        {tx("extra.micReadyHintPrefix")} <span lang="hi">हिंदी</span>,{" "}
        {tx("extra.micReadyHintSuffix")}
      </>
    );
  };

  if (compact) {
    return (
      <section className={styles.compactPanel} aria-label={tx("extra.voiceCorrectionLabel")}>
        <div className={styles.compactInfo}>
          {isRecording ? (
            <>
              <Button
                variant="destructive"
                onClick={onStopRecording}
                leadingIcon={<Square size={16} />}
              >
                {t("voice.stopRecording")} ({formatSeconds(elapsedSeconds)})
              </Button>
              <Button variant="quiet" onClick={onCancelRecording} leadingIcon={<X size={16} />}>
                {t("common.cancel")}
              </Button>
            </>
          ) : (
            <Button
              variant="secondary"
              disabled={micDisabled}
              onClick={onStartRecording}
              leadingIcon={
                canRecordAudio && isBrowserSupported && isSecureContext ? (
                  <Mic size={18} />
                ) : (
                  <MicOff size={18} />
                )
              }
            >
              {getStatusLabel()}
            </Button>
          )}
          {!isRecording && <span className={styles.compactText}>{getHintText()}</span>}
        </div>

        {isTranscribing && <LoadingState label={t("voice.transcribing")} />}

        {recorderError && (
          <div className={styles.fullWidthAlert}>
            <Alert
              variant="warning"
              title={tx("extra.micIssue")}
              actions={
                <Button variant="secondary" onClick={onClearError}>
                  {t("common.dismiss")}
                </Button>
              }
            >
              {recorderError}
            </Alert>
          </div>
        )}
      </section>
    );
  }

  const micReady = canRecordAudio && isBrowserSupported && isSecureContext;

  if (!compact && !micReady && !isRecording) {
    return (
      <section className={styles.unavailablePanel} aria-label={tx("extra.voiceControlLabel")}>
        <div className={styles.unavailableRow}>
          <button
            type="button"
            className={`${styles.micButton} ${styles.micButtonCompact}`}
            disabled
            aria-label={getStatusLabel()}
            aria-describedby={noteId}
            onClick={onStartRecording}
          >
            <MicOff size={24} strokeWidth={2} aria-hidden="true" />
          </button>
          <div className={styles.unavailableCopy}>
            <div className={styles.statusTitle}>{getStatusLabel()}</div>
            <p id={noteId} className={styles.hint}>
              {getHintText()}
            </p>
          </div>
        </div>

        {isTranscribing && <LoadingState label={t("voice.transcribing")} />}

        {recorderError && (
          <div className={styles.fullWidthAlert}>
            <Alert
              variant="warning"
              title={tx("extra.micIssue")}
              actions={
                <Button variant="secondary" onClick={onClearError}>
                  {t("common.dismiss")}
                </Button>
              }
            >
              {recorderError}
            </Alert>
          </div>
        )}
      </section>
    );
  }

  return (
    <section className={styles.panel} aria-label={tx("extra.voiceControlLabel")}>
      {!isRecording ? (
        <button
          type="button"
          className={styles.micButton}
          disabled={micDisabled}
          aria-label={getStatusLabel()}
          aria-describedby={noteId}
          onClick={onStartRecording}
        >
          {canRecordAudio && isBrowserSupported && isSecureContext ? (
            <Mic size={40} strokeWidth={2} aria-hidden="true" />
          ) : (
            <MicOff size={36} strokeWidth={2} aria-hidden="true" />
          )}
        </button>
      ) : (
        <button
          type="button"
          className={`${styles.micButton} ${styles.micButtonRecording}`}
          aria-label={t("voice.stopRecording")}
          aria-describedby={noteId}
          onClick={onStopRecording}
        >
          <Square size={32} strokeWidth={2.2} aria-hidden="true" />
        </button>
      )}

      <div className={styles.statusTitle}>{getStatusLabel()}</div>

      {isRecording && (
        <>
          <div
            className={styles.timer}
            aria-label={tx("extra.elapsedTime", {
              seconds: elapsedSeconds,
              max: MAX_RECORDING_SECONDS,
            })}
          >
            {formatSeconds(elapsedSeconds)} / {formatSeconds(MAX_RECORDING_SECONDS)}
          </div>
          <div className={styles.levelTrack} aria-hidden="true">
            <div
              className={styles.levelFill}
              style={{ width: `${Math.max(4, Math.round(audioLevel * 100))}%` }}
            />
          </div>
          <div className={styles.recordingControls}>
            <Button
              variant="primary"
              onClick={onStopRecording}
              leadingIcon={<Square size={18} />}
            >
              {t("voice.stopRecording")}
            </Button>
            <Button
              variant="secondary"
              onClick={onCancelRecording}
              leadingIcon={<X size={18} />}
            >
              {t("common.cancel")}
            </Button>
          </div>
        </>
      )}

      {isTranscribing && <LoadingState label={t("voice.transcribing")} />}

      <p id={noteId} className={styles.hint}>
        {getHintText()}
      </p>

      {recorderError && (
        <div className={styles.fullWidthAlert}>
          <Alert
            variant="warning"
            title={tx("extra.micIssue")}
            actions={
              <Button variant="secondary" onClick={onClearError}>
                {t("common.dismiss")}
              </Button>
            }
          >
            {recorderError}
          </Alert>
        </div>
      )}
    </section>
  );
}
