import { Alert } from "../../components/ui";
import { splitChangedSegment, type PlanDiffSummary } from "../../utils/planDiff";
import { useHomeText } from "./homeLabels";
import styles from "./PlanChangeSummary.module.css";

export interface PlanChangeSummaryProps {
  diff: PlanDiffSummary;
}

export function PlanChangeSummary({ diff }: PlanChangeSummaryProps) {
  const { tx } = useHomeText();

  return (
    <Alert
      variant={diff.anyApprovalInvalidated ? "warning" : "info"}
      title={tx("extra.planDiffTitle", { from: diff.fromVersion, to: diff.toVersion })}
    >
      <div>{tx("extra.changesApplied")}</div>
      <ul className={styles.list}>
        {diff.actionChanges.map((item) => (
          <li key={`${item.actionId}-${item.kind}`} className={styles.changeLine}>
            <div className={styles.changeHeading}>
              <strong>{item.actionTitle}</strong>
              {item.kind === "added" && tx("extra.addedToPlan")}
              {item.kind === "removed" && tx("extra.removedFromPlan")}
              {item.approvalInvalidated && (
                <span className={styles.reapproveBadge}>{tx("extra.approvalClearedBadge")}</span>
              )}
            </div>
            {item.fieldChanges.length > 0 && (
              <ul className={styles.fieldList}>
                {item.fieldChanges.map((fc) => {
                  const seg = splitChangedSegment(fc.before, fc.after);
                  return (
                    <li key={fc.field}>
                      <span>{fc.label}: </span>
                      {seg.prefix}
                      {seg.removed && <span className={styles.before}>{seg.removed}</span>}
                      {seg.removed && seg.added ? " → " : ""}
                      {seg.added && <span className={styles.after}>{seg.added}</span>}
                      {seg.suffix}
                    </li>
                  );
                })}
              </ul>
            )}
          </li>
        ))}
      </ul>
      {diff.anyApprovalInvalidated && (
        <div className={styles.invalidatedNote}>
          {tx("extra.reapprovalDiffNote")}
        </div>
      )}
    </Alert>
  );
}
