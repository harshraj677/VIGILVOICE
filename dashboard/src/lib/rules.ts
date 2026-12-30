// Which buttons to offer. The backend decides; this only avoids offering what it would
// refuse. With development sign-in the officer's id or role may be unknown (null), and
// then the action is offered and the backend's answer is shown.
import type { Alert, Incident, Officer, Role } from "@/lib/api/types";
import type { Phrase } from "@/lib/i18n";

type Me = Pick<Officer, "id" | "role">;
export interface Rule { show: boolean; blocked: Phrase | null }
const hide: Rule = { show: false, blocked: null };
const allow = (blocked: Phrase | null | false = null): Rule => ({ show: true, blocked: blocked || null });
const notSupervisor = (me: Me) => me.role !== null && me.role !== "supervisor";
const notMine = (assignedTo: string | null, me: Me) => me.id !== null && assignedTo !== me.id;

export function alertRules(a: Pick<Alert, "status" | "assignedTo">, me: Me) {
  const closed = a.status === "resolved" || a.status === "dismissed";
  const others = notMine(a.assignedTo, me);
  const onlyOwner = notSupervisor(me) && others;
  const owner: Phrase = "Only the assigned officer or a supervisor can do this.";
  const decide = a.status === "under_review" ? allow(others && "Only the assigned officer can decide this alert.")
    : a.status === "escalated" ? allow(notSupervisor(me) && "An escalated alert waits for a supervisor.") : hide;
  return {
    acknowledge: a.status === "open" ? allow(a.assignedTo !== null && others && "This alert is assigned to another officer.") : hide,
    startReview: a.status === "acknowledged" ? allow(others && "Only the assigned officer can start the review.")
      : a.status === "escalated" ? allow(notSupervisor(me) && "An escalated alert waits for a supervisor.") : hide,
    assign: closed ? hide : allow(notSupervisor(me) && a.assignedTo !== null && "Only a supervisor can reassign an alert."),
    note: closed ? hide : allow(onlyOwner && owner),
    escalate: ["open", "acknowledged", "under_review"].includes(a.status) ? allow(onlyOwner && owner) : hide,
    decide,
    incident: a.status === "open" || a.status === "dismissed" ? hide : allow(),
  };
}

export function incidentRules(i: Pick<Incident, "status" | "assignedTo">, me: Me) {
  if (i.status === "closed") return { edit: hide, assign: hide, start: hide, resolve: hide, close: hide, reopen: hide };
  const edit = allow(notSupervisor(me) && notMine(i.assignedTo, me) && "Only the assigned officer or a supervisor can do this.");
  const supervisor = allow(notSupervisor(me) && "Only a supervisor can do this.");
  return {
    edit,
    assign: supervisor,
    start: i.status === "open" ? edit : hide,
    resolve: i.status === "open" || i.status === "in_progress" ? edit : hide,
    close: supervisor,
    reopen: i.status === "resolved" ? supervisor : hide,
  };
}

const REVIEW: Role[] = ["monitor", "supervisor"];
/** Which pages a role can use, from ACCESS_CONTROL.md. The backend enforces it on every request. */
const PAGES: Record<string, Role[]> = {
  "/": ["monitor", "supervisor", "auditor", "admin"], "/live": REVIEW, "/recordings": REVIEW, "/alerts": REVIEW, "/incidents": REVIEW,
  "/transcripts": REVIEW, "/player": REVIEW, "/reports": ["supervisor", "auditor"], "/audit": ["supervisor", "auditor"],
  "/admin": ["monitor", "supervisor", "admin"],
};
export const mayOpen = (path: string, role: Role | null) => {
  const roles = PAGES[path.length > 1 ? path.replace(/\/$/, "") : path];
  return !roles || role === null || roles.includes(role);
};
export const reviews = (role: Role | null) => role === null || REVIEW.includes(role);
