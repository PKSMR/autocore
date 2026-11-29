import { RefreshCw } from "lucide-react";
import { Alert, Button } from "../../components/ui";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { useHomeText } from "./homeLabels";
import styles from "./CapabilityNotice.module.css";

function localizeCapabilityHeadline(
  rawHeadline: string,
  t: (k: string) => string,
  uiLanguage: "en" | "hi",
): string {
  if (uiLanguage === "en") return rawHeadline;
  switch (rawHeadline) {
    case "Demo access required":
      return t("status.demoRequiredTitle");
    case "Checking AutoCore availability...":
      return t("status.checkingTitle");
    case "Backend unavailable":
      return t("status.backendUnavailable");
    case "Voice & typing ready":
      return t("status.voiceAndTypingReady");
    case "Voice & text rules ready":
      return t("status.voiceAndTextRulesReady");
    case "Voice recognition preparing — typing works now":
      return t("status.voicePreparing");
    case "Ready for typing & Wispr Flow dictation":
      return t("status.typingOnlyHeadline");
    case "Command understanding unavailable":
      return t("status.interpreterUnavailable");
    default:
      return rawHeadline;
  }
}

function localizeCapabilityDetail(
  rawDetail: string,
  t: (k: string) => string,
  uiLanguage: "en" | "hi",
): string {
  if (uiLanguage === "en") return rawDetail;
  if (rawDetail.startsWith("Protected demo mode is active")) return t("status.demoRequiredDetail");
  if (rawDetail.startsWith("Connecting to the local AutoCore service")) return t("status.checkingDetail");
  if (rawDetail.startsWith("The AutoCore backend is not reachable")) return t("status.backendUnavailableDetail");
  if (rawDetail.startsWith("Local speech recognition and language understanding")) return t("status.voiceAndTypingDetail");
  if (rawDetail.startsWith("Local speech recognition is warming up")) return t("status.voiceWarmingDetail");
  if (rawDetail.startsWith("Local speech recognition is ready. Built-in")) return t("status.voiceRulesDetail");
  if (rawDetail.startsWith("Voice recording is unavailable on this device")) return t("status.typingOnlyDetail");
  return rawDetail;
}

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
  const { t, tx, uiLanguage } = useHomeText();

  const headline = localizeCapabilityHeadline(statusHeadline, t, uiLanguage);
  const detail = localizeCapabilityDetail(statusDetail, t, uiLanguage);

  const needsProminentNotice =
    backendStatus !== "available" ||
    !canInterpretCommands ||
    capabilities?.stt.state === "downloading";

  if (!needsProminentNotice && capabilities) {
    return (
      <section className={styles.compactStrip} aria-label={tx("extra.systemDetails")}>
        <details className={styles.details}>
          <summary className={styles.summary}>
            <span>
              {headline} — {tx("extra.technicalModelDetails")}
            </span>
          </summary>
          <div className={styles.compactBody}>
            <p className={styles.compactLead}>{detail}</p>
            <ul className={styles.detailList}>
              <li>
                {tx("extra.speechSttLabel")}: {capabilities.stt.name} — {capabilities.stt.state}
              </li>
              <li>
                {tx("extra.llmLabel")}: {capabilities.llm.name} — {capabilities.llm.state}
              </li>
              <li>
                {tx("extra.rulesLabel")}:{" "}
                {capabilities.deterministic_fallback_available
                  ? tx("extra.available")
                  : tx("extra.unavailable")}
              </li>
              <li>
                {tx("extra.defaultTimezoneLabel")}: {capabilities.default_timezone}
              </li>
            </ul>
            <Button
              variant="secondary"
              onClick={() => void refresh()}
              loading={loading}
              leadingIcon={<RefreshCw size={16} />}
            >
              {tx("extra.refreshStatus")}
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
      title={headline}
      actions={
        <Button
          variant="secondary"
          onClick={() => void refresh()}
          loading={loading}
          leadingIcon={<RefreshCw size={16} />}
        >
          {backendStatus === "unavailable" ? t("status.retryConnection") : tx("extra.refreshStatus")}
        </Button>
      }
    >
      <div>{detail}</div>
      {capabilities && (
        <details className={styles.details}>
          <summary className={styles.summary}>{tx("extra.technicalModelDetails")}</summary>
          <ul className={styles.detailList}>
            <li>
              {tx("extra.speechSttLabel")}: {capabilities.stt.name} — {capabilities.stt.state}
            </li>
            <li>
              {tx("extra.llmLabel")}: {capabilities.llm.name} — {capabilities.llm.state}
            </li>
            <li>
              {tx("extra.rulesLabel")}:{" "}
              {capabilities.deterministic_fallback_available
                ? tx("extra.available")
                : tx("extra.unavailable")}
            </li>
            <li>
              {tx("extra.defaultTimezoneLabel")}: {capabilities.default_timezone}
            </li>
          </ul>
        </details>
      )}
    </Alert>
  );
}
