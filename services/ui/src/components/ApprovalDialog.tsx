import type { PendingApproval } from "../types/contracts";

interface Props {
  approval: PendingApproval;
  onDecision: (decision: "approve" | "decline") => void;
}

export function ApprovalDialog({ approval, onDecision }: Props) {
  return (
    <div className="card" role="dialog" aria-label="Budget Approval Required">
      <h4>Budget Approval Required (U4)</h4>
      <p>
        Action: <strong>{approval.action}</strong>
      </p>
      <p>
        Estimated step cost: <strong>${approval.estimate_usd.toFixed(3)}</strong> | Already spent:{" "}
        <strong>${approval.spent_usd.toFixed(3)}</strong> (soft limit ${approval.limit_usd.toFixed(2)})
      </p>
      <div style={{ display: "flex", gap: "0.75rem" }}>
        <button className="btn" onClick={() => onDecision("approve")}>
          Approve
        </button>
        <button className="btn danger" onClick={() => onDecision("decline")}>
          Decline
        </button>
      </div>
    </div>
  );
}
