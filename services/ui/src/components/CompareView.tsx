import type { CompareOut } from "../types/contracts";

export function CompareView({ data }: { data: CompareOut }) {
  return (
    <div className="card" aria-label="Compare Ideas View">
      <h3>Side-by-Side Comparison (U9)</h3>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th align="left">Dimension</th>
            <th align="left">{data.a.idea.title}</th>
            <th align="left">{data.b.idea.title}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Verdict / Score</td>
            <td>
              {data.a.verdict?.verdict || "—"} ({data.a.verdict?.score?.toFixed(1) ?? "—"})
            </td>
            <td>
              {data.b.verdict?.verdict || "—"} ({data.b.verdict?.score?.toFixed(1) ?? "—"})
            </td>
          </tr>
          {data.dimensions.map((dim) => (
            <tr key={dim}>
              <td>{dim}</td>
              <td>{data.a.scores[dim] !== null && data.a.scores[dim] !== undefined ? data.a.scores[dim] : "—"}</td>
              <td>{data.b.scores[dim] !== null && data.b.scores[dim] !== undefined ? data.b.scores[dim] : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
