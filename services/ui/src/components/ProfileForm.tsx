import { useState } from "react";
import type { StudentProfile } from "../types/contracts";

interface Props {
  initial?: Partial<StudentProfile>;
  onSave: (data: Omit<StudentProfile, "user_id" | "version">) => Promise<void> | void;
}

export function ProfileForm({ initial, onSave }: Props) {
  const [skillsText, setSkillsText] = useState((initial?.skills || ["python", "react"]).join(", "));
  const [hours, setHours] = useState(initial?.hours_per_week ?? 10);
  const [weeks, setWeeks] = useState(initial?.weeks_available ?? 12);
  const [team, setTeam] = useState(initial?.team_size ?? 1);
  const [compute, setCompute] = useState<"laptop" | "free_gpu" | "paid">(
    initial?.compute ?? "laptop"
  );
  const [goal, setGoal] = useState<"startup" | "portfolio" | "course_project">(
    initial?.goal ?? "portfolio"
  );
  const [interestsText, setInterestsText] = useState(
    (initial?.interests || ["devtools"]).join(", ")
  );
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSavedMsg(null);
    const skills = skillsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (skills.length === 0) {
      setError("Please enter at least one skill.");
      return;
    }
    if (hours < 1 || hours > 80) {
      setError("Hours per week must be between 1 and 80.");
      return;
    }
    if (weeks < 1 || weeks > 52) {
      setError("Weeks available must be between 1 and 52.");
      return;
    }
    const interests = interestsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    await onSave({
      skills,
      hours_per_week: hours,
      weeks_available: weeks,
      team_size: team,
      compute,
      goal,
      interests,
    });
    setSavedMsg("Profile saved.");
  };

  return (
    <form className="card" onSubmit={handleSubmit} aria-label="Student Profile Form">
      <h3>Student Profile (U1)</h3>
      <label>
        Skills (comma-separated)
        <input
          aria-label="Skills"
          value={skillsText}
          onChange={(e) => setSkillsText(e.target.value)}
        />
      </label>
      <div className="grid-2">
        <label>
          Hours per week
          <input
            type="number"
            aria-label="Hours per week"
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
          />
        </label>
        <label>
          Weeks available
          <input
            type="number"
            aria-label="Weeks available"
            value={weeks}
            onChange={(e) => setWeeks(Number(e.target.value))}
          />
        </label>
        <label>
          Team size
          <input
            type="number"
            aria-label="Team size"
            min={1}
            max={10}
            value={team}
            onChange={(e) => setTeam(Number(e.target.value))}
          />
        </label>
        <label>
          Compute
          <select
            aria-label="Compute"
            value={compute}
            onChange={(e) => setCompute(e.target.value as "laptop" | "free_gpu" | "paid")}
          >
            <option value="laptop">laptop</option>
            <option value="free_gpu">free_gpu</option>
            <option value="paid">paid</option>
          </select>
        </label>
        <label>
          Goal
          <select
            aria-label="Goal"
            value={goal}
            onChange={(e) => setGoal(e.target.value as "startup" | "portfolio" | "course_project")}
          >
            <option value="portfolio">portfolio</option>
            <option value="startup">startup</option>
            <option value="course_project">course_project</option>
          </select>
        </label>
        <label>
          Interests (comma-separated)
          <input
            aria-label="Interests"
            value={interestsText}
            onChange={(e) => setInterestsText(e.target.value)}
          />
        </label>
      </div>
      {error && <p className="error-text" role="alert">{error}</p>}
      {savedMsg && <p>{savedMsg}</p>}
      <button className="btn" type="submit">
        Save Profile
      </button>
    </form>
  );
}
