// Does the running service fit this screen? A program keeps the code it was started with.
import type { Version } from "@/lib/api/types";
import { label, phrase, type Lang } from "@/lib/i18n";

/** The same number as CONTRACT in backend/vigilvoice/build.py. */
export const CONTRACT = 2;
const NAMES: Record<string, string> = { live: "Live worker", detection: "Detection worker", bridge: "SIP bridge" };

/** `status` is the HTTP status when the version could not be read. */
export function versionProblem(v: Version | null, status?: number, lang: Lang = "en"): string | null {
  if (status === 404) return phrase(lang, "The running API is older than this screen: it has no version, and version {n} is needed. Restart the API.", { n: CONTRACT });
  if (!v) return null; // not reachable: said elsewhere
  if (v.contract < CONTRACT) return phrase(lang, "The running API is older than this screen: it has version {is}, and version {n} is needed. Restart the API.", { is: v.contract, n: CONTRACT });
  if (v.contract > CONTRACT) return phrase(lang, "This screen is older than the running API. Reload the page.");
  if (v.outdated.length) return phrase(lang, "Running with other code than the API: {services}. Restart what is named here.", { services: v.outdated.map((s) => label(lang, NAMES[s] ?? s)).join(", ") });
  return null;
}
