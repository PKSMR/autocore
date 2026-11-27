import { RefreshCw } from "lucide-react";
import { Alert, Button } from "../../components/ui";
import { useCapabilities } from "../../context/CapabilitiesContext";
import styles from "./CapabilityNotice.module.css";

export function CapabilityNotice() {
  const {
    capabilities,
    backendStatus,
    loading,
    canRecordAudio,
    canInterpretCommands,
    statusHeadline,
    statusDetail,
    refresh,
  } = useCapabilities();

  const needsProminentNotice =
    backendStatus !== "available" ||
    !canInterpretCommands ||
    capabilities?.stt.state === "downloading" ||
    capabilities?.stt.state === "initializing";

  if (!needsProminentNotice && capabilities) {
    return (
      <section className={styles.compactStrip} aria-label="System details">
        <details className={styles.details}>
          <summary className={styles.summary}>
            <span>
              {statusHeadline} — Technical model details
            </span>
          </summary>
          <div className={styles.compactBody}>
            <p className={styles.compactLead}>{statusDetail}</p>
            <ul className={styles.detailList}>
              <li>
                Speech (STT): {capabilities.stt.name} — {capabilities.stt.state}
              </li>
              <li>
                Language model (LLM): {capabilities.llm.name} — {capabilities.llm.state}
              </li>
              <li>
                Built-in text rules:{" "}
                {capabilities.deterministic_fallback_available ? "available" : "unavailable"}
              </li>
              <li>Default timezone: {capabilities.default_timezone}</li>
            </ul>
            <Button
              variant="secondary"
              onClick={() => void refresh()}
              loading={loading}
              leadingIcon={<RefreshCw size={16} />}
            >
              Refresh status
            </Button>
          </div>
        </details>
      </section>
    );
  }

  const variant =
    backendStatus === "unavailable"
      ? "error"
      : backendStatus === "available" && canRecordAudio
        ? "success"
        : backendStatus === "available" && !canInterpretCommands
          ? "warning"
          : "info";

  return (
    <Alert
      variant={variant}
      title={statusHeadline}
      actions={
        <Button
          variant="secondary"
          onClick={() => void refresh()}
          loading={loading}
          leadingIcon={<RefreshCw size={16} />}
        >
          {backendStatus === "unavailable" ? "Retry connection" : "Refresh status"}
        </Button>
      }
    >
      <div>{statusDetail}</div>
      {capabilities && (
        <details className={styles.details}>
          <summary className={styles.summary}>Technical model details</summary>
          <ul className={styles.detailList}>
            <li>
              Speech (STT): {capabilities.stt.name} — {capabilities.stt.state}
            </li>
            <li>
              Language model (LLM): {capabilities.llm.name} — {capabilities.llm.state}
            </li>
            <li>
              Built-in text rules:{" "}
              {capabilities.deterministic_fallback_available ? "available" : "unavailable"}
            </li>
            <li>Default timezone: {capabilities.default_timezone}</li>
          </ul>
        </details>
      )}
    </Alert>
  );
}
