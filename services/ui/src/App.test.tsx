import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApprovalDialog } from "./components/ApprovalDialog";
import { CompareView } from "./components/CompareView";
import { ProfileForm } from "./components/ProfileForm";
import { RunLive } from "./components/RunLive";
import { InsufficientEvidence, VerdictCard } from "./components/VerdictCard";
import type { CompareOut, Verdict } from "./types/contracts";

function makeVerdict(overrides: Partial<Verdict> = {}): Verdict {
  return {
    idea_id: "idea_1",
    version: 1,
    run_id: "run_1",
    verdict: "GO",
    stability: "STABLE",
    score: 76.5,
    confidence: 0.85,
    gates: {
      evidence: "pass",
      feasibility: "pass",
      risk: "pass",
      duplicate: "pass",
      detail: {},
    },
    weights: {
      demand_pain: 15,
      competition: 15,
      differentiation: 15,
      feasibility: 25,
      risk: 10,
      learning: 20,
    },
    thresholds: { T_go: 70, T_no: 50, floor: 1.5 },
    scores: [
      {
        dimension: "demand_pain",
        score: 4.0,
        confidence: 0.8,
        evidence_ids: ["card_1#c0"],
        features: {},
        reason: "Clear recurring complaints",
        rubric_version: "demand_pain@v1",
        model: "scorer-lora@v1",
        abstained: false,
      },
    ],
    weakest_dimension: "competition",
    reasons: ["All gates pass"],
    flips: [],
    what_would_make_go: [],
    sensitivity: { runs: 14, flipped: 0 },
    versions: { engine: "m11@v1", rubrics: "r2", profile_weights: "w1" },
    n_sources: 5,
    n_platforms: 3,
    ...overrides,
  };
}

describe("UI Components", () => {
  it("renders VerdictCard for GO, PIVOT, NO-GO, and BORDERLINE flips", () => {
    const { rerender } = render(<VerdictCard verdict={makeVerdict({ verdict: "GO" })} />);
    expect(screen.getByText("GO")).toBeInTheDocument();
    expect(screen.getByText("STABLE")).toBeInTheDocument();

    rerender(
      <VerdictCard
        verdict={makeVerdict({
          verdict: "PIVOT",
          stability: "BORDERLINE",
          flips: ["feasibility -20% -> NO-GO"],
          what_would_make_go: [
            { change: "Narrow segment", dimension: "competition", delta: 1, new_score: 74, new_verdict: "GO", stable: true },
          ],
        })}
      />
    );
    expect(screen.getByText("PIVOT")).toBeInTheDocument();
    expect(screen.getByText("BORDERLINE")).toBeInTheDocument();
    expect(screen.getByText(/feasibility -20%/)).toBeInTheDocument();

    rerender(<VerdictCard verdict={makeVerdict({ verdict: "NO-GO" })} />);
    expect(screen.getByText("NO-GO")).toBeInTheDocument();
  });

  it("renders InsufficientEvidence with missing reasons and no score", () => {
    render(
      <InsufficientEvidence
        verdict={makeVerdict({
          verdict: "INSUFFICIENT_EVIDENCE",
          score: null,
          reasons: ["Only 1 source found; need at least 3 across 2 platforms."],
        })}
      />
    );
    expect(screen.getByText("INSUFFICIENT EVIDENCE")).toBeInTheDocument();
    expect(screen.getByText(/Only 1 source found/)).toBeInTheDocument();
    expect(screen.queryByText(/\/ 100/)).not.toBeInTheDocument();
  });

  it("renders ApprovalDialog and triggers approve/decline", async () => {
    const user = userEvent.setup();
    const onDecision = vi.fn();
    render(
      <ApprovalDialog
        approval={{ action: "deep_search", estimate_usd: 0.04, spent_usd: 0.02, limit_usd: 0.05 }}
        onDecision={onDecision}
      />
    );
    expect(screen.getByText(/\$0\.040/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecision).toHaveBeenCalledWith("approve");
    await user.click(screen.getByRole("button", { name: "Decline" }));
    expect(onDecision).toHaveBeenCalledWith("decline");
  });

  it("validates ProfileForm hours and saves valid input", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn();
    render(<ProfileForm onSave={onSave} />);

    const hoursInput = screen.getByLabelText("Hours per week");
    await user.clear(hoursInput);
    await user.type(hoursInput, "0");
    await user.click(screen.getByRole("button", { name: "Save Profile" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/between 1 and 80/);
    expect(onSave).not.toHaveBeenCalled();

    await user.clear(hoursInput);
    await user.type(hoursInput, "12");
    await user.click(screen.getByRole("button", { name: "Save Profile" }));
    expect(onSave).toHaveBeenCalledTimes(1);
  });

  it("streams RunLive updates from EventSource", async () => {
    const instances: Array<{ onmessage: ((e: MessageEvent) => void) | null; close: () => void }> = [];
    class MockES {
      onmessage: ((e: MessageEvent) => void) | null = null;
      close = vi.fn();
      constructor() {
        instances.push(this);
      }
    }
    vi.stubGlobal("EventSource", MockES);

    render(<RunLive runId="r_ui" />);
    await vi.waitFor(() => expect(instances.length).toBe(1));

    act(() => {
      instances[0].onmessage?.({
        data: JSON.stringify({
          run_id: "r_ui",
          seq: 1,
          type: "agent_started",
          agent: "demand_scorer",
          message: "scoring demand_pain",
          data: {},
          spend_usd: 0.0012,
          ts: "2026-12-05T00:00:00Z",
        }),
      } as MessageEvent);
    });

    expect(await screen.findByText("demand_scorer")).toBeInTheDocument();
    expect(screen.getByText("$0.0012")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("renders CompareView across six dimensions", () => {
    const data: CompareOut = {
      a: {
        idea: { id: "i1", user_id: "u1", title: "Idea Alpha", source: "own" },
        version: null,
        verdict: makeVerdict({ score: 78 }),
        scores: { demand_pain: 4, competition: 3, differentiation: 4, feasibility: 4, risk: 5, learning: 4 },
      },
      b: {
        idea: { id: "i2", user_id: "u1", title: "Idea Beta", source: "generated" },
        version: null,
        verdict: makeVerdict({ verdict: "PIVOT", score: 62 }),
        scores: { demand_pain: 3, competition: 2, differentiation: 3, feasibility: 3, risk: 4, learning: 5 },
      },
      dimensions: ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"],
    };
    render(<CompareView data={data} />);
    expect(screen.getByText("Idea Alpha")).toBeInTheDocument();
    expect(screen.getByText("Idea Beta")).toBeInTheDocument();
    expect(screen.getByText("demand_pain")).toBeInTheDocument();
    expect(screen.getByText("learning")).toBeInTheDocument();
  });
});
