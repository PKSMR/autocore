import { useEffect, useId, useRef } from "react";
import { X } from "lucide-react";
import { Alert, Button, Card } from "../../components/ui";
import { useHomeText } from "./homeLabels";
import styles from "./OnboardingGuide.module.css";

export interface OnboardingGuideProps {
  open: boolean;
  isReplay: boolean;
  onDismiss: (markCompleted: boolean) => void;
  returnFocusTo?: () => HTMLElement | null;
}

export function OnboardingGuide({
  open,
  isReplay,
  onDismiss,
  returnFocusTo,
}: OnboardingGuideProps) {
  const {
    t,
    tx,
    uiLanguage,
    setUiLanguage,
    assistedMode,
    setAssistedMode,
  } = useHomeText();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (open && isReplay) {
      headingRef.current?.focus();
    }
  }, [isReplay, open]);

  if (!open) return null;

  const handleClose = (markCompleted: boolean) => {
    onDismiss(markCompleted);
    if (isReplay) {
      requestAnimationFrame(() => {
        returnFocusTo?.()?.focus();
      });
    }
  };

  return (
    <section
      aria-labelledby={headingId}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          handleClose(true);
        }
      }}
    >
      <Card variant="strong" className={styles.card}>
        <div className={styles.header}>
          <div className={styles.titleGroup}>
            <h2 id={headingId} ref={headingRef} tabIndex={-1} className={styles.title}>
              {t("onboarding.title")}
            </h2>
            <p className={styles.subtitle}>{t("onboarding.subtitle")}</p>
          </div>
          <Button
            variant="quiet"
            onClick={() => handleClose(true)}
            leadingIcon={<X size={16} />}
            aria-label={t("common.dismiss")}
          >
            {t("common.dismiss")}
          </Button>
        </div>

        <div className={styles.stepsGrid}>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{t("onboarding.stepLanguage")}</h3>
            <div className={styles.optionRow} role="group" aria-label={t("onboarding.stepLanguage")}>
              <button
                type="button"
                aria-pressed={uiLanguage === "en"}
                className={[styles.optionBtn, uiLanguage === "en" ? styles.optionBtnActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setUiLanguage("en")}
              >
                {t("settings.uiLanguageEn")}
              </button>
              <button
                type="button"
                aria-pressed={uiLanguage === "hi"}
                className={[styles.optionBtn, uiLanguage === "hi" ? styles.optionBtnActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setUiLanguage("hi")}
              >
                {t("settings.uiLanguageHi")}
              </button>
            </div>
          </div>

          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{t("onboarding.stepGuided")}</h3>
            <div className={styles.optionRow} role="group" aria-label={t("onboarding.stepGuided")}>
              <button
                type="button"
                aria-pressed={!assistedMode}
                className={[styles.optionBtn, !assistedMode ? styles.optionBtnActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setAssistedMode(false)}
              >
                {t("settings.assistedModeOff")}
              </button>
              <button
                type="button"
                aria-pressed={assistedMode}
                className={[styles.optionBtn, assistedMode ? styles.optionBtnActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setAssistedMode(true)}
              >
                {t("settings.assistedModeOn")}
              </button>
            </div>
          </div>
        </div>

        <Alert variant="info" title={t("onboarding.stepSafety")}>
          {t("onboarding.safetyNote")}
        </Alert>

        <div className={styles.stepsGrid}>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{tx("extra.onboardingMicTitle")}</h3>
            <p className={styles.stepBody}>{tx("extra.onboardingMicDesc")}</p>
          </div>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{tx("extra.onboardingClarifyTitle")}</h3>
            <p className={styles.stepBody}>{tx("extra.onboardingClarifyDesc")}</p>
          </div>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{tx("extra.onboardingApprovalTitle")}</h3>
            <p className={styles.stepBody}>{tx("extra.onboardingApprovalDesc")}</p>
          </div>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{tx("extra.onboardingDraftsTitle")}</h3>
            <p className={styles.stepBody}>{tx("extra.onboardingDraftsDesc")}</p>
          </div>
          <div className={styles.stepBox}>
            <h3 className={styles.stepTitle}>{tx("extra.onboardingA11yTitle")}</h3>
            <p className={styles.stepBody}>{tx("extra.onboardingA11yDesc")}</p>
          </div>
        </div>

        <div className={styles.footer}>
          <Button variant="primary" onClick={() => handleClose(true)}>
            {t("onboarding.finish")}
          </Button>
          <Button variant="secondary" onClick={() => handleClose(true)}>
            {t("onboarding.skip")}
          </Button>
        </div>
      </Card>
    </section>
  );
}
