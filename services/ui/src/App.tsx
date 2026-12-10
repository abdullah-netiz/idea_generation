import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { ApprovalDialog } from "./components/ApprovalDialog";
import { CompareView } from "./components/CompareView";
import { ProfileForm } from "./components/ProfileForm";
import { RunLive } from "./components/RunLive";
import { VerdictCard } from "./components/VerdictCard";
import type {
  ClarifyQuestion,
  CompareOut,
  Idea,
  PendingApproval,
  RunEvent,
  StudentProfile,
  Verdict,
} from "./types/contracts";

function AuthPage({ onAuth }: { onAuth: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"login" | "register">("register");
  const [err, setErr] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const res =
        mode === "register" ? await api.register(email, password) : await api.login(email, password);
      localStorage.setItem("token", res.access_token);
      onAuth();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <h2>{mode === "register" ? "Sign Up" : "Log In"}</h2>
      <label>
        Email
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>
        Password (min 8 chars)
        <input
          type="password"
          required
          minLength={8}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {err && <p className="error-text">{err}</p>}
      <button className="btn" type="submit">
        {mode === "register" ? "Create Account" : "Sign In"}
      </button>
      <button
        type="button"
        className="btn secondary"
        style={{ marginLeft: "0.75rem" }}
        onClick={() => setMode(mode === "register" ? "login" : "register")}
      >
        Switch to {mode === "register" ? "Login" : "Register"}
      </button>
    </form>
  );
}

function ValidatePage() {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const [ideaId, setIdeaId] = useState<string | null>(null);
  const [questions, setQuestions] = useState<ClarifyQuestion[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [approval, setApproval] = useState<PendingApproval | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const pollRun = useCallback(async (id: string) => {
    try {
      const st = await api.getRun(id);
      if (st.status === "waiting_user") {
        if (st.pending_approval) setApproval(st.pending_approval);
        if (st.questions && st.questions.length > 0) setQuestions(st.questions);
      } else if (st.status === "done" && st.result) {
        setVerdict(st.result as Verdict);
        setApproval(null);
        setQuestions([]);
      } else if (st.status === "failed" || st.status === "stopped") {
        setErr(st.error || `Run ${st.status}`);
      }
    } catch (ex) {
      setErr((ex as Error).message);
    }
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setVerdict(null);
    setQuestions([]);
    setApproval(null);
    try {
      const res = await api.startValidate(title, text);
      setRunId(res.run_id);
      if (res.idea_id) setIdeaId(res.idea_id);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const onTerminal = useCallback(
    (ev: RunEvent) => {
      if (ev.type === "result" && ev.data) {
        setVerdict(ev.data as unknown as Verdict);
      } else if (runId) {
        void pollRun(runId);
      }
    },
    [pollRun, runId]
  );

  const submitAnswers = async () => {
    if (!runId) return;
    const res = await api.answerRun(runId, answers);
    setQuestions([]);
    if (res.result) setVerdict(res.result as Verdict);
  };

  const handleDecision = async (decision: "approve" | "decline") => {
    if (!runId) return;
    const res = await api.approveRun(runId, decision);
    setApproval(null);
    if (res.result) setVerdict(res.result as Verdict);
  };

  return (
    <div>
      <form className="card" onSubmit={handleSubmit}>
        <h3>Validate an Idea (U5–U8, U10)</h3>
        <label>
          Idea Title
          <input required value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label>
          Description
          <textarea required rows={3} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        {err && <p className="error-text">{err}</p>}
        <button className="btn" type="submit">
          Validate Idea
        </button>
      </form>

      {runId && <RunLive runId={runId} onTerminalEvent={onTerminal} />}

      {questions.length > 0 && (
        <div className="card">
          <h4>Clarifying Questions (U5)</h4>
          {questions.map((q) => (
            <label key={q.field}>
              {q.question}
              <input
                value={answers[q.field] || ""}
                placeholder={q.options.join(" / ")}
                onChange={(e) => setAnswers({ ...answers, [q.field]: e.target.value })}
              />
            </label>
          ))}
          <button className="btn" onClick={submitAnswers}>
            Submit Answers
          </button>
        </div>
      )}

      {approval && <ApprovalDialog approval={approval} onDecision={handleDecision} />}

      {verdict && (
        <VerdictCard
          verdict={verdict}
          onApplyWhatIf={
            ideaId
              ? async (idx) => {
                  const v2 = await api.whatIf(ideaId, idx);
                  setVerdict(v2);
                }
              : undefined
          }
          onChallenge={
            ideaId
              ? async (claim, dimension) => {
                  const v2 = await api.challenge(ideaId, claim, dimension);
                  setVerdict(v2);
                }
              : undefined
          }
        />
      )}
    </div>
  );
}

function DiscoverPage() {
  const [niche, setNiche] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const [result, setResult] = useState<{
    ranked_ideas?: Array<{ idea: { title: string; one_liner: string }; verdict: Verdict }>;
    dropped_ideas?: Array<{ title: string; reason: string }>;
  } | null>(null);
  const [approval, setApproval] = useState<PendingApproval | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setResult(null);
    const res = await api.startDiscover(niche);
    setRunId(res.run_id);
  };

  const onTerminal = useCallback(
    async (ev: RunEvent) => {
      if (ev.type === "result") {
        setResult(ev.data as typeof result);
      } else if (ev.type === "approval_required" && runId) {
        const st = await api.getRun(runId);
        if (st.pending_approval) setApproval(st.pending_approval);
      }
    },
    [runId]
  );

  return (
    <div>
      <form className="card" onSubmit={submit}>
        <h3>Discover Ideas (U2)</h3>
        <label>
          Optional Niche Wish (e.g. devtools, edtech)
          <input value={niche} onChange={(e) => setNiche(e.target.value)} />
        </label>
        <button className="btn" type="submit">
          Discover Projects
        </button>
      </form>
      {runId && <RunLive runId={runId} onTerminalEvent={onTerminal} />}
      {approval && runId && (
        <ApprovalDialog
          approval={approval}
          onDecision={async (d) => {
            const res = await api.approveRun(runId, d);
            setApproval(null);
            if (res.result) setResult(res.result as typeof result);
          }}
        />
      )}
      {result?.ranked_ideas?.map((item, i) => (
        <div key={i}>
          <h4>
            #{i + 1} {item.idea.title}
          </h4>
          <p>{item.idea.one_liner}</p>
          {item.verdict && <VerdictCard verdict={item.verdict} />}
        </div>
      ))}
      {result?.dropped_ideas && result.dropped_ideas.length > 0 && (
        <div className="card">
          <h4>Dropped by Skeptic / Clone Filter</h4>
          <ul>
            {result.dropped_ideas.map((d, i) => (
              <li key={i}>
                <strong>{d.title}</strong>: {d.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function HistoryPage() {
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [selA, setSelA] = useState("");
  const [selB, setSelB] = useState("");
  const [compareData, setCompareData] = useState<CompareOut | null>(null);

  useEffect(() => {
    void api.listIdeas().then((list) => {
      setIdeas(list);
      if (list.length >= 2) {
        setSelA(list[0].id);
        setSelB(list[1].id);
      }
    });
  }, []);

  return (
    <div>
      <div className="card">
        <h3>Idea History (U9)</h3>
        <ul>
          {ideas.map((it) => (
            <li key={it.id}>
              <strong>{it.title}</strong> ({it.source})
            </li>
          ))}
        </ul>
        {ideas.length >= 2 && (
          <div className="grid-2">
            <select value={selA} onChange={(e) => setSelA(e.target.value)}>
              {ideas.map((it) => (
                <option key={it.id} value={it.id}>
                  {it.title}
                </option>
              ))}
            </select>
            <select value={selB} onChange={(e) => setSelB(e.target.value)}>
              {ideas.map((it) => (
                <option key={it.id} value={it.id}>
                  {it.title}
                </option>
              ))}
            </select>
            <button
              className="btn"
              onClick={async () => setCompareData(await api.compare(selA, selB))}
            >
              Compare Selected
            </button>
          </div>
        )}
      </div>
      {compareData && <CompareView data={compareData} />}
    </div>
  );
}

export function App() {
  const [authed, setAuthed] = useState(() => Boolean(localStorage.getItem("token")));
  const [profile, setProfile] = useState<StudentProfile | null>(null);

  useEffect(() => {
    if (authed) {
      void api.getProfile().then(setProfile).catch(() => undefined);
    }
  }, [authed]);

  return (
    <BrowserRouter>
      <nav className="nav">
        <strong>Idea Validator</strong>
        {authed && (
          <>
            <NavLink to="/">Validate</NavLink>
            <NavLink to="/discover">Discover</NavLink>
            <NavLink to="/profile">Profile</NavLink>
            <NavLink to="/history">History & Compare</NavLink>
            <button
              className="btn secondary"
              style={{ marginLeft: "auto" }}
              onClick={() => {
                localStorage.removeItem("token");
                setAuthed(false);
              }}
            >
              Log out
            </button>
          </>
        )}
      </nav>
      <main className="container">
        {!authed ? (
          <AuthPage onAuth={() => setAuthed(true)} />
        ) : (
          <Routes>
            <Route path="/" element={<ValidatePage />} />
            <Route path="/discover" element={<DiscoverPage />} />
            <Route
              path="/profile"
              element={
                <ProfileForm
                  initial={profile ?? undefined}
                  onSave={async (p) => setProfile(await api.updateProfile(p))}
                />
              }
            />
            <Route path="/history" element={<HistoryPage />} />
          </Routes>
        )}
      </main>
    </BrowserRouter>
  );
}
export default App;
