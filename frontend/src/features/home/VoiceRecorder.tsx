import { useId } from "react";
import { Mic, MicOff, Square, X } from "lucide-react";
import { Alert, Button, LoadingState } from "../../components/ui";
import { MAX_RECORDING_SECONDS, type RecorderStatus } from "../../hooks/useVoiceRecorder";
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
    if (isRecording) return "Listening — speak clearly";
    if (isRequesting) return "Waiting for microphone permission...";
    if (isTranscribing) return "Transcribing your recording...";
    if (!isBrowserSupported) return "Microphone recording unsupported in this browser";
    if (!isSecureContext) return "Microphone requires localhost or HTTPS";
    if (!canRecordAudio) return "Voice recording unavailable";
    return compact ? "Speak a correction" : "Start speaking";
  };

  const getHintText = () => {
    if (isRecording) {
      return "Up to 60 seconds (10 MB). When you stop, AutoCore places the text in the box below for your review.";
    }
    if (!isBrowserSupported) {
      return "Your browser does not support audio recording. You can type or dictate with Wispr Flow below.";
    }
    if (!isSecureContext) {
      return "Open AutoCore on localhost or HTTPS to record audio. Typing and Wispr Flow dictation still work.";
    }
    if (!canRecordAudio) {
      return (
        sttDetail ||
        "Local speech recognition is not ready right now. Typing and Wispr Flow dictation work normally below."
      );
    }
    return (
      <>
        Tap to record an instruction in English, <span lang="hi">हिंदी</span>, or Hinglish.
        Nothing runs until you review and approve.
      </>
    );
  };

  if (compact) {
    return (
      <section className={styles.compactPanel} aria-label="Voice correction control">
        <div className={styles.compactInfo}>
          {isRecording ? (
            <>
              <Button
                variant="destructive"
                onClick={onStopRecording}
                leadingIcon={<Square size={16} />}
              >
                Stop recording ({formatSeconds(elapsedSeconds)})
              </Button>
              <Button variant="quiet" onClick={onCancelRecording} leadingIcon={<X size={16} />}>
                Cancel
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

        {isTranscribing && <LoadingState label="Transcribing your recording..." />}

        {recorderError && (
          <div className={styles.fullWidthAlert}>
            <Alert
              variant="warning"
              title="Microphone issue"
              actions={
                <Button variant="secondary" onClick={onClearError}>
                  Dismiss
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
      <section className={styles.unavailablePanel} aria-label="Voice input control">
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

        {isTranscribing && <LoadingState label="Transcribing your recording..." />}

        {recorderError && (
          <div className={styles.fullWidthAlert}>
            <Alert
              variant="warning"
              title="Microphone issue"
              actions={
                <Button variant="secondary" onClick={onClearError}>
                  Dismiss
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
    <section className={styles.panel} aria-label="Voice input control">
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
          aria-label="Stop recording"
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
            aria-label={`Elapsed time ${elapsedSeconds} seconds of ${MAX_RECORDING_SECONDS}`}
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
              Stop recording
            </Button>
            <Button
              variant="secondary"
              onClick={onCancelRecording}
              leadingIcon={<X size={18} />}
            >
              Cancel
            </Button>
          </div>
        </>
      )}

      {isTranscribing && <LoadingState label="Transcribing your recording..." />}

      <p id={noteId} className={styles.hint}>
        {getHintText()}
      </p>

      {recorderError && (
        <div className={styles.fullWidthAlert}>
          <Alert
            variant="warning"
            title="Microphone issue"
            actions={
              <Button variant="secondary" onClick={onClearError}>
                Dismiss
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
