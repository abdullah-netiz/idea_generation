import { useEffect, useState } from "react";
import { getApiBaseUrl } from "../api/client";
import type { RunEvent } from "../types/contracts";

interface Props {
  runId: string;
  onTerminalEvent?: (ev: RunEvent) => void;
}

export function RunLive({ runId, onTerminalEvent }: Props) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [currentAgent, setCurrentAgent] = useState<string>("orchestrator");
  const [spendUsd, setSpendUsd] = useState<number>(0);

  useEffect(() => {
    let es: EventSource | null = null;
    let active = true;

    async function connect() {
      const base = await getApiBaseUrl();
      if (!active) return;
      const token = localStorage.getItem("token") || "";
      const url = `${base}/runs/${runId}/events?token=${encodeURIComponent(token)}`;
      es = new EventSource(url);
      es.onmessage = (msg) => {
        try {
          const ev = JSON.parse(msg.data) as RunEvent;
          setEvents((prev) => [...prev, ev]);
          if (ev.agent) setCurrentAgent(ev.agent);
          if (typeof ev.spend_usd === "number") setSpendUsd(ev.spend_usd);
          if (["result", "error", "budget", "question", "approval_required"].includes(ev.type)) {
            onTerminalEvent?.(ev);
          }
          if (["result", "error", "budget"].includes(ev.type)) {
            es?.close();
          }
        } catch {
          // ignore malformed heartbeat
        }
      };
    }

    connect();
    return () => {
      active = false;
      es?.close();
    };
  }, [runId, onTerminalEvent]);

  return (
    <div className="card" aria-label="Live Agent Progress">
      <h4>Live Agents (U3)</h4>
      <p>
        Running agent: <strong>{currentAgent}</strong> | Spend:{" "}
        <strong>${spendUsd.toFixed(4)}</strong>
      </p>
      <ul>
        {events.map((ev, idx) => (
          <li key={`${ev.seq}-${idx}`}>
            <code>[{ev.type}]</code> {ev.agent ? `(${ev.agent}) ` : ""}
            {ev.message}
          </li>
        ))}
      </ul>
    </div>
  );
}
