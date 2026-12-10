import type { Verdict } from "../types/contracts";

interface Props {
  verdict: Verdict;
  onApplyWhatIf?: (changeIndex: number) => void;
  onChallenge?: (claim: string, dimension: string) => void;
}

export function InsufficientEvidence({ verdict }: { verdict: Verdict }) {
  return (
    <div className="card" aria-label="Insufficient Evidence Card">
      <div>
        <span className="badge INSUFFICIENT_EVIDENCE">INSUFFICIENT EVIDENCE</span>
        {verdict.cache_hit && <span className="badge STABLE">CACHE HIT</span>}
      </div>
      <h3>Cannot issue a score yet (U10)</h3>
      <p>
        The engine abstained rather than guessing. Confidence: {verdict.confidence.toFixed(2)} |{" "}
        Sources: {verdict.n_sources} across {verdict.n_platforms} platform(s).
      </p>
      <h4>What was missing</h4>
      <ul>
        {verdict.reasons.map((r, i) => (
          <li key={i}>{r}</li>
        ))}
        {verdict.gates.detail.evidence && <li>{verdict.gates.detail.evidence}</li>}
      </ul>
    </div>
  );
}

export function VerdictCard({ verdict, onApplyWhatIf, onChallenge }: Props) {
  if (verdict.verdict === "INSUFFICIENT_EVIDENCE") {
    return <InsufficientEvidence verdict={verdict} />;
  }

  return (
    <div className="card" aria-label="Verdict Card">
      <div>
        <span className={`badge ${verdict.verdict}`}>{verdict.verdict}</span>
        {verdict.stability && (
          <span className={`badge ${verdict.stability}`}>{verdict.stability}</span>
        )}
        {verdict.cache_hit && <span className="badge STABLE">CACHE HIT</span>}
      </div>

      <h3>
        Version {verdict.version} — Score:{" "}
        {verdict.score !== null ? verdict.score.toFixed(1) : "N/A"} / 100
      </h3>
      <p>
        Confidence: <strong>{verdict.confidence.toFixed(2)}</strong> | Sources:{" "}
        <strong>{verdict.n_sources}</strong> ({verdict.n_platforms} platforms) | Weakest:{" "}
        <strong>{verdict.weakest_dimension || "none"}</strong>
      </p>

      <h4>Hard Gates</h4>
      <ul>
        <li>Evidence: {verdict.gates.evidence}</li>
        <li>Feasibility: {verdict.gates.feasibility}</li>
        <li>Risk: {verdict.gates.risk}</li>
        <li>Duplicate: {verdict.gates.duplicate}</li>
      </ul>

      {verdict.stability === "BORDERLINE" && verdict.flips.length > 0 && (
        <div>
          <h4>Sensitivity Flips ({verdict.sensitivity.flipped}/{verdict.sensitivity.runs})</h4>
          <ul>
            {verdict.flips.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        </div>
      )}

      <h4>Six Dimensions</h4>
      {verdict.scores.map((ds) => {
        const w = verdict.weights[ds.dimension] ?? 0;
        const pct = ds.score !== null ? (ds.score / 5) * 100 : 0;
        return (
          <div key={ds.dimension} style={{ marginBottom: "0.75rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <strong>
                {ds.dimension} (weight {w}%)
              </strong>
              <span>
                {ds.score !== null ? `${ds.score.toFixed(1)} / 5` : "ABSTAINED"} (conf{" "}
                {ds.confidence.toFixed(2)})
              </span>
            </div>
            <div className="bar-bg">
              <div className="bar-fill" style={{ width: `${pct}%` }} />
            </div>
            <p style={{ margin: "0.25rem 0", fontSize: "0.9rem" }}>
              {ds.reason}{" "}
              {ds.evidence_ids.length > 0 && (
                <span>
                  [Evidence: {ds.evidence_ids.join(", ")}]
                </span>
              )}
            </p>
            {onChallenge && ds.reason && (
              <button
                className="btn secondary"
                style={{ fontSize: "0.78rem", padding: "0.25rem 0.6rem" }}
                onClick={() => onChallenge(ds.reason, ds.dimension)}
              >
                Challenge
              </button>
            )}
          </div>
        );
      })}

      {verdict.what_would_make_go.length > 0 && (
        <div>
          <h4>What Would Make This GO? (U7)</h4>
          {verdict.what_would_make_go.map((w, idx) => (
            <div
              key={idx}
              style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.4rem" }}
            >
              <span>
                {w.change} → {w.new_score !== null ? w.new_score.toFixed(1) : "N/A"} ({w.new_verdict})
              </span>
              {onApplyWhatIf && (
                <button className="btn" onClick={() => onApplyWhatIf(idx)}>
                  Apply
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
