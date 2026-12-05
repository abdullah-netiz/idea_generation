"""Self-contained HTML dashboard (no external CDN). Fetches ./dashboard/data and renders
tables plus inline SVG bar charts. Served at GET /dashboard."""

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgenticOps Dashboard</title>
<style>
:root { --bg:#f7f7f5; --card:#ffffff; --fg:#1d1d1b; --muted:#6b6b66; --line:#e2e2dc;
        --bar:#3b6ea5; --bar2:#c0703a; --bad:#b3261e; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161615; --card:#1f1f1d; --fg:#ececea; --muted:#a3a39d; --line:#33332f;
          --bar:#6f9fd6; --bar2:#e09a63; --bad:#f2847b; }
}
* { box-sizing: border-box; }
body { margin:0; padding:16px; background:var(--bg); color:var(--fg);
       font:14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { font-size:20px; margin:0 0 4px; }
h2 { font-size:15px; margin:0 0 10px; }
.sub { color:var(--muted); margin-bottom:16px; }
.grid { display:grid; gap:12px; grid-template-columns:repeat(auto-fit, minmax(300px, 1fr)); }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px;
        overflow-x:auto; }
.kpis { display:grid; gap:12px; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr));
        margin-bottom:12px; }
.kpi .v { font-size:24px; font-weight:600; font-variant-numeric:tabular-nums; }
.kpi .l { color:var(--muted); font-size:12px; }
table { border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; }
th, td { text-align:left; padding:4px 6px; border-bottom:1px solid var(--line); }
th { color:var(--muted); font-weight:500; font-size:12px; }
td.n, th.n { text-align:right; }
svg text { fill:var(--fg); font-size:11px; }
.err { color:var(--bad); }
</style>
</head>
<body>
<h1>AgenticOps</h1>
<div class="sub" id="sub">Loading&hellip;</div>
<div class="kpis" id="kpis"></div>
<div class="grid">
  <div class="card"><h2>Cost per verdict (mean USD)</h2><div id="cost"></div></div>
  <div class="card"><h2>Latency per agent (ms)</h2><div id="lat"></div></div>
  <div class="card"><h2>Approvals</h2><div id="appr"></div></div>
  <div class="card"><h2>Recent runs</h2><div id="runs"></div></div>
</div>
<script>
function esc(s) {
  return String(s).replace(/[&<>"']/g, function (c) {
    return {"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[c];
  });
}
function fmt(v, d) { return v === null || v === undefined ? "n/a" : Number(v).toFixed(d); }
function bars(rows, series) {
  // rows: [{label, values:[...]}], series: [{name, color}]
  if (!rows.length) return '<div class="sub">No data yet.</div>';
  var max = 0;
  rows.forEach(function (r) { r.values.forEach(function (v) { if (v > max) max = v; }); });
  if (max <= 0) max = 1;
  var rowH = 14 * series.length + 10, labelW = 150, w = 460, barW = w - labelW - 60;
  var h = rows.length * rowH + 6;
  var out = '<svg viewBox="0 0 ' + w + ' ' + h + '" width="100%" role="img">';
  rows.forEach(function (r, i) {
    var y = i * rowH + 4;
    out += '<text x="0" y="' + (y + 11) + '">' + esc(r.label).slice(0, 24) + '</text>';
    r.values.forEach(function (v, j) {
      var bw = Math.max(1, (v || 0) / max * barW), by = y + j * 14;
      out += '<rect x="' + labelW + '" y="' + by + '" width="' + bw + '" height="11" rx="2"'
           + ' fill="' + series[j].color + '"><title>' + esc(series[j].name) + ': '
           + esc(v) + '</title></rect>';
      out += '<text x="' + (labelW + bw + 4) + '" y="' + (by + 10) + '">' + esc(v) + '</text>';
    });
  });
  return out + '</svg>';
}
function table(head, rows) {
  var t = '<table><tr>' + head.map(function (h) {
    return '<th' + (h.n ? ' class="n"' : '') + '>' + esc(h.t) + '</th>'; }).join('') + '</tr>';
  rows.forEach(function (r) {
    t += '<tr>' + r.map(function (c, i) {
      return '<td' + (head[i].n ? ' class="n"' : '') + '>' + esc(c) + '</td>'; }).join('')
      + '</tr>';
  });
  return t + '</table>';
}
function kpi(label, value) {
  return '<div class="card kpi"><div class="v">' + esc(value) + '</div><div class="l">'
       + esc(label) + '</div></div>';
}
var css = getComputedStyle(document.documentElement);
var C1 = css.getPropertyValue('--bar').trim(), C2 = css.getPropertyValue('--bar2').trim();
Promise.all([
  fetch('dashboard/data').then(function (r) { return r.json(); }),
  fetch('runs?limit=15').then(function (r) { return r.json(); })
]).then(function (res) {
  var d = res[0], runs = res[1].runs || [];
  document.getElementById('sub').textContent =
    d.runs + ' runs, ' + d.steps + ' steps, total cost $' + fmt(d.total_cost_usd, 4);
  document.getElementById('kpis').innerHTML =
    kpi('Mean cost per verdict (USD)', fmt(d.cost_per_verdict.mean_usd, 4)) +
    kpi('Cache hit rate', d.cache.hit_rate === null ? 'n/a'
        : (d.cache.hit_rate * 100).toFixed(1) + '%') +
    kpi('Scorer fallbacks', d.scorer_fallbacks) +
    kpi('Approvals', d.approvals.total) +
    kpi('Blocked injections', d.blocked_injections.total) +
    kpi('Over-budget runs', d.over_budget_runs.count);
  var cv = d.cost_per_verdict;
  document.getElementById('cost').innerHTML = bars(Object.keys(cv.by_verdict).map(function (k) {
    return {label: k + ' (' + cv.verdict_counts[k] + ')', values: [cv.by_verdict[k] || 0]};
  }), [{name: 'mean USD', color: C1}]);
  var lat = d.latency_per_agent;
  document.getElementById('lat').innerHTML = bars(Object.keys(lat).map(function (a) {
    return {label: a, values: [lat[a].p50_ms || 0, lat[a].p95_ms || 0]};
  }), [{name: 'p50', color: C1}, {name: 'p95', color: C2}]) +
    '<div class="sub">blue p50, orange p95</div>';
  var ap = d.approvals.by_decision;
  document.getElementById('appr').innerHTML = table([{t: 'Decision'}, {t: 'Count', n: 1}],
    Object.keys(ap).map(function (k) { return [k, ap[k]]; }));
  document.getElementById('runs').innerHTML = table(
    [{t: 'Run'}, {t: 'Status'}, {t: 'Verdict'}, {t: 'Steps', n: 1}, {t: 'Cost', n: 1},
     {t: 'Latency ms', n: 1}, {t: 'Errors', n: 1}],
    runs.map(function (r) {
      return [r.run_id, r.status, r.verdict || '', r.steps, fmt(r.cost_usd, 4),
              r.latency_ms, r.errors];
    }));
}).catch(function (e) {
  var s = document.getElementById('sub');
  s.className = 'sub err';
  s.textContent = 'Could not load dashboard data: ' + e;
});
</script>
</body>
</html>
"""
