// One vocabulary for how hard a session is. It drives color everywhere a
// session appears, so the week reads at a glance.
export type Effort = "unknown" | "easy" | "long" | "hard" | "strength" | "rest" | "cross";

const HARD = /threshold|tempo|interval|\breps?\b|race|vo2|speed|hill|fartlek|workout|marathon pace|progression|\d+\s*x\s*\d/i;

const EFFORTS: readonly string[] = ["unknown", "easy", "long", "hard", "strength", "rest", "cross"];

export function sessionEffort(session: { sport?: string | null; title?: string | null; name?: string | null; effort?: string | null }): Effort {
  const sport = session.sport || "";
  const title = session.title || session.name || "";
  if (sport === "rest") return "rest";
  if (sport === "strength") return "strength";
  if (sport && sport !== "running") return "cross";
  // A recorded run that Coach or the runner has already called. The title is only a guess.
  if (session.effort && EFFORTS.includes(session.effort)) return session.effort as Effort;
  if (/long/i.test(title)) return "long";
  if (HARD.test(title)) return "hard";
  return "easy";
}

export const EFFORT_LABEL: Record<Effort, string> = {
  unknown: "Effort unconfirmed", easy: "Easy run", long: "Long run", hard: "Hard session", strength: "Strength", rest: "Rest day", cross: "Cross-training",
};
