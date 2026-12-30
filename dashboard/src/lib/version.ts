// Does the running service fit this screen? A program keeps the code it was started with.
import type { Version } from "@/lib/api/types";

/** The same number as CONTRACT in backend/vigilvoice/build.py. */
export const CONTRACT = 2;
const NAMES: Record<string, string> = { live: "live worker", detection: "detection worker", bridge: "SIP bridge" };

/** `status` is the HTTP status when the version could not be read. */
export function versionProblem(v: Version | null, status?: number): string | null {
  if (status === 404) return `The running API is older than this screen (it has no version; version ${CONTRACT} is needed). Restart the API.`;
  if (!v) return null; // not reachable: said elsewhere
  if (v.contract < CONTRACT) return `The running API is older than this screen (version ${v.contract}; ${CONTRACT} is needed). Restart the API.`;
  if (v.contract > CONTRACT) return "This screen is older than the running API. Reload the page.";
  if (v.outdated.length) return `Running with other code than the API: ${v.outdated.map((s) => NAMES[s] ?? s).join(", ")}. Restart ${v.outdated.length === 1 ? "it" : "them"}.`;
  return null;
}
