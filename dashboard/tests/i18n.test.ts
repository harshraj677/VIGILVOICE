import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ALERT_STATUSES, FINDING_CATEGORIES, SEVERITIES } from "@/lib/api/types";
import { ACTIONS, assessmentLabel, callStatusLabel, categoryLabel, categoryShort, decisionLabel, incidentStatusLabel, languageLabel, severityLabel, sideLabel, statusLabel, timeSpan, words } from "@/lib/format";
import { label, phrase, plain, quoteIn, readable, reasonFor, say, textIn, type Phrase, type ReportTranslation } from "@/lib/i18n";
import { PHRASES } from "@/lib/phrases";

const kannada = /[\u0c80-\u0cff]/;
const slots = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();

const hindi = /[\u0900-\u097f]/;
const OTHERS = { kn: /[\u0900-\u0963\u0966-\u0c7f\u0d00-\u0d7f]/, hi: /[\u0980-\u0d7f]/ };
const own = { kn: kannada, hi: hindi };
const all = Object.entries(PHRASES).map(([en, [kn, hi]]) => [en, { kn, hi }] as const);

describe("the phrases of the dashboard", () => {
  it.each(["kn", "hi"] as const)("are in the right script in %s, with every placeholder", (lang) => {
    for (const [en, both] of all) {
      const text = both[lang].replace(/Ravi, रवि, ರವಿ/, ""); // the example of a search
      expect(slots(text), en).toEqual(slots(en));
      if (/[a-z]/i.test(en.replace(/\{\w+\}|\|.*/g, "")) && !["{from} to {to}|state", "{action} by {name}"].includes(en)) expect(text, en).toMatch(own[lang]);
      expect(text, en).not.toMatch(OTHERS[lang]);
      expect(text, en).toBe(text.normalize("NFC"));
      expect(text, en).not.toMatch(/^\s|\s$| {2}/);
      // Only names, codes and formats stay in English letters.
      expect((text.replace(/\{\w+\}/g, "").match(/[A-Za-z_]{2,}/g) ?? []).filter((w) => w !== "AI" && !en.includes(w)), en).toEqual([]);
    }
  });
  it("has every category, severity, status, role, side and answer that a page can show", () => {
    const shown = [
      ...[...FINDING_CATEGORIES, "help_request", "other"].flatMap((c) => [categoryLabel(c), categoryShort(c)]), ...SEVERITIES.map(severityLabel),
      ...[...ALERT_STATUSES, "pending_review", "reviewed"].map(statusLabel), ...["open", "in_progress", "resolved", "closed"].map(incidentStatusLabel), ...["inmate", "outside", null].map(sideLabel),
      ...["confirmed", "unclear", "false_alarm"].flatMap((k) => [assessmentLabel(k), decisionLabel(k)]), ...["queued", "live", "transcribing", "analysing", "complete", "partial", "failed"].map(callStatusLabel),
      ...Object.values(ACTIONS),
      ...["low", "medium", "high", "none", "some", "explicit", "implied", "unclear", "monitor", "supervisor", "auditor", "admin", "pending", "processing", "completed", "partial", "failed",
        "ended", "expired", "ended_by_officer", "party_left", "room_closed", "capture_failed", "capture_lost", "capture_start_failed", "capture_not_started", "worker_lost", "worker_stopped", "no_worker", "no_authority", "too_many_sessions", "budget_exhausted", "not_permitted", "recording_cut_short", "recording_not_stored", "stream_lost",
        "authorization_withdrawn", "authority_revoked", "authority_expired", "database_lost", "storage_full", "original_missing", "original_hash_mismatch", "unsupported_format", "unreadable_audio", "all_parts_failed", "attempts_spent", "abandoned",
        "queue_unavailable", "transcription_failed", "transcription_unavailable", "no_audio", "recording_failed"].map(words),
    ];
    for (const s of shown) {
      expect(label("kn", s), s).toMatch(kannada); expect(label("hi", s), s).toMatch(hindi); expect(label("en", s)).toBe(s);
    }
  });
  it.each(["kn", "hi"] as const)("tells the severities and the states of an alert apart in %s", (lang) => {
    expect(new Set(SEVERITIES.map((s) => label(lang, severityLabel(s)))).size).toBe(SEVERITIES.length);
    expect(new Set(ALERT_STATUSES.map((s) => label(lang, statusLabel(s)))).size).toBe(ALERT_STATUSES.length);
  });
  it("keeps denials and doubts", () => {
    const proof = all.filter(([en]) => /not proof/.test(en));
    expect(proof.length).toBeGreaterThan(2);
    for (const [en, { kn, hi }] of proof) { expect(kn, en).toMatch(/ಸಾಕ್ಷ್ಯವಲ್ಲ/); expect(hi, en).toMatch(/सबूत नहीं/); }
    for (const [en, { kn, hi }] of all.filter(([en]) => /^Possible (?!once)/.test(en))) { expect(kn, en).toMatch(/ಸಂಭವನೀಯ/); expect(hi, en).toMatch(/संभावित/); }
    // A sentence that denies something in English denies it in the others.
    const denials = all.filter(([en]) => /\b(not|no|none|cannot|never|nothing|nobody|without)\b/i.test(en));
    expect(denials.length).toBeGreaterThan(200);
    for (const [en, { kn, hi }] of denials) {
      expect(kn, en).toMatch(/ಲ್ಲ|ಬೇಡಿ|ಬಾರದು|ಬಳಸದ|ಒಂದನ್ನು ಮಾತ್ರ/);
      expect(hi, en).toMatch(/नहीं|(^| )न |बिना|अमान्य|केवल एक/);
    }
  });
  it("leaves English exactly as it was", () => {
    expect(phrase("en", "{from} to {to}", { from: "0:03", to: "0:05" })).toBe("0:03 to 0:05");
    expect(phrase("en", "Print")).toBe("Print");
    for (const [en] of all) if (!en.includes("|")) expect(plain("en", en as Phrase)).toBe(en);
    expect(plain("en", "Open|account")).toBe("Open");
  });
});

describe("a report in Kannada", () => {
  const k: ReportTranslation = {
    state: "partial", reason: null, not_translated: 1, texts: { "He may go.": { text: "ಅವನು ಹೋಗಬಹುದು.", uncertain: false } },
    quotes: [{ segment_id: "7", start: 4, end: 9, text: "ಹೋಗು", uncertain: true }],
  };
  it("gives a translation only for the very same words", () => {
    expect(textIn(k, "He may go.")!.text).toBe("ಅವನು ಹೋಗಬಹುದು.");
    for (const other of ["He may go", "He will go.", "constructor", "toString"]) expect(textIn(k, other)).toBeNull();
    expect(textIn(null, "He may go.")).toBeNull();
  });
  it("finds a quote by its place in its line", () => {
    expect(quoteIn(k, "7", { start: 4, end: 9 })!.uncertain).toBe(true);
    expect(quoteIn(k, "7", { start: 4, end: 8 })).toBeNull();
    expect(quoteIn(k, "8", { start: 4, end: 9 })).toBeNull();
    expect(quoteIn(k, "7", null)).toBeNull();
  });
  it("needs no translation for words said in the officer's language", () => {
    expect(readable("kn", "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ")).toBe(true); // mixed, but mostly Kannada
    expect(readable("kn", "If he gives a statement, ಸರಿ ಇರಲ್ಲ")).toBe(false);
    expect(readable("kn", "मार देंगे")).toBe(false);
    expect(readable("kn", "")).toBe(true);
    expect(readable("hi", "मार देंगे", "hi")).toBe(true);
    expect(readable("hi", "मी येतो", "mr")).toBe(false); // Marathi, in the same letters
    expect(readable("hi", "ನಿನ್ನ ಕೈ ಮುರಿಯುತ್ತೇನೆ", "kn")).toBe(false);
  });
  it("shows the same times in every language", () => {
    for (const w of [{ startMs: 3000, endMs: 5000, timing: "word" }, { startMs: 61_000, endMs: 61_400, timing: "estimated" }]) {
      const digits = (s: string) => s.match(/≈|\d+:\d+/g);
      for (const lang of ["kn", "hi"] as const) expect(digits(timeSpan(w, lang))).toEqual(digits(timeSpan(w)));
    }
    expect(languageLabel("kn", "kn")).toBe("ಕನ್ನಡ");
    expect(languageLabel("hi")).toBe("Hindi");
  });
  it("says why there is no translation, for every code of the backend", () => {
    const codes: [string | null, Phrase][] = [
      ["limit_spent", "Today's limit of the translation service is spent."], ["rate_limited:429:day", "Today's limit of the translation service is spent."],
      ["rate_limited:429", "The translation service is busy. Try again in a minute."], ["detection_paused:rate", "The translation service is busy. Try again in a minute."],
      ["auth:401", "The translation service refuses the system's key or settings. Tell an administrator."], ["detection_paused:setup", "The translation service refuses the system's key or settings. Tell an administrator."],
      ["transient:503", "The translation service did not answer."], [null, "The translation did not pass the checks on its meaning."],
    ];
    for (const [code, said] of codes) expect(reasonFor(code)).toBe(said);
  });
});

describe("what the backend says", () => {
  const python = "../backend/vigilvoice/";
  const sources = readdirSync(python).filter((f) => f.endsWith(".py")).map((f) => readFileSync(python + f, "utf8"));
  const text = (literals: string) => [...literals.matchAll(/f?"((?:[^"\\]|\\.)*)"/g)].map((m) => m[1]).join("");
  /** Every message in the call `name(`, with the values of an f-string replaced by a likely one. */
  const messages = (pattern: RegExp) => sources.flatMap((s) => [...s.matchAll(pattern)].map((m) => text(m[1]!))).filter((m) => m.includes(" "));
  const sample = (m: string) => m.replace(/\{(before|alert\.status|status)[^}]*\}/g, "in progress").replace(/\{[A-Z_]+\}/g, "50");
  it("is translated, message by message", () => {
    const said = [
      ...messages(/ApiError\(\s*\d+,\s*((?:f?"(?:[^"\\]|\\.)*"\s*)+)/g), ...messages(/refuse\(\s*\d+,\s*"\w+",\s*((?:f?"(?:[^"\\]|\\.)*"\s*)+)/g),
      ...messages(/^(?:SIGN_IN|UNAVAILABLE|WRONG|ASK|WAIT|EXPIRED|OVER|FAILED|NOT_AUDIO|TOO_LARGE|REQUEST_TOO_LARGE|NO_KEY|KEY_REUSED|SAME_AUDIO|NO_AUTHORITY|NO_DECLARATION|SAVE_FAILED|NOT_FOUND) = (".*")$/gm),
    ].filter((m) => !/\{what\}/.test(m)).map(sample);
    said.push(...["change this incident", "link alerts", "assign this incident", "add notes", "change its status", "escalate this alert"].map((x) => `Only the assigned officer or a supervisor can ${x}.`));
    expect(said.length).toBeGreaterThan(70);
    for (const lang of ["kn", "hi"] as const) expect(said.filter((m) => say(lang, m) === null || !own[lang].test(say(lang, m)!)), lang).toEqual([]);
  });
  it("is translated when it is put together from several sentences", () => {
    for (const m of ["It worked in the last 5 minutes, but sends no heartbeat. None waiting.", "3 overdue. It may not be running. 2 waiting.", "Google refused the API key (400). Check GEMINI_API_KEY, then start the worker again. None waiting.",
      "Transcription of recordings is switched off. 4 waiting.", "None is set. Monitored calls are refused.", "It was stopped. 2 overdue. None waiting."])
      for (const lang of ["kn", "hi"] as const) { const s = say(lang, m); expect(s, m).toMatch(own[lang]); expect(s, m).not.toMatch(/None|minutes|worker|[{}]/); if (m.includes("GEMINI")) expect(s, m).toContain("GEMINI_API_KEY"); expect(s!.match(/\d+/g), m).toEqual(m.match(/\d+/g)); }
  });
  it("has every state of a service and every security control", () => {
    const posture = readFileSync(`${python}posture.py`, "utf8"), provider = readFileSync(`${python}provider.py`, "utf8").split("def explain")[1]!; // and what follows it: the same for Sarvam
    const names = [...posture.matchAll(/say\("([^"]+)"/g), ...sources.join("\n").matchAll(/service\("([^"]+)"|worker\("([^"]+)"/g)].map((m) => m[1] ?? m[2]!);
    expect(names.length).toBeGreaterThan(15);
    expect(names.filter((n) => !own.hi.test(label("hi", n)) || !own.kn.test(label("kn", n)))).toEqual([]);
    const literals = (s: string) => [...s.matchAll(/((?:f?"(?:[^"\\]|\\.)*"\s*)+)/g)].map((m) => text(m[1]!)).filter((x) => /^[A-Zf].* .*\.$/.test(x.trim()) && !x.includes("{"));
    const details = [...literals(posture.split("found = [")[1]!), ...literals(provider.replace(/"""[^]*?"""/, ""))];
    expect(details.length).toBeGreaterThan(20);
    expect(details.map((d) => d.trim()).filter((d) => say("kn", d) === null || say("hi", d) === null)).toEqual([]);
  });
  it("is translated when the dashboard says it itself", () => {
    const own_ = ["client.ts", "endpoints.ts"].flatMap((f) => [...readFileSync(`src/lib/api/${f}`, "utf8").matchAll(/ApiError\(0, "([^"]+)"|^ {2}\d+: "([^"]+)"|: "([A-Z][^"]+\.)"/gm)].map((m) => m[1] ?? m[2] ?? m[3]!));
    expect(own_.length).toBeGreaterThan(5);
    expect(own_.filter((m) => say("kn", m) === null)).toEqual([]);
  });
  it("leaves no words of the screens untranslated", () => {
    const files = (d: string): string[] => readdirSync(d, { withFileTypes: true }).flatMap((f) => (f.isDirectory() ? files(`${d}/${f.name}`) : f.name.endsWith(".tsx") ? [`${d}/${f.name}`] : []));
    // A sentence, a label or an attribute that is plain English in the source.
    const plainEnglish = files("src").flatMap((f) => [...readFileSync(f, "utf8").matchAll(/(?:title|label|description|placeholder|hint|note|head|submit|aria-label)="([^"]*[a-z][^"]*)"|>\s*([A-Z][a-z]+(?: [a-z]+)+[^<>{}]*)</g)].map((m) => `${f}: ${m[1] ?? m[2]}`)).filter((x) => !/: [a-z]+_[a-z_]+$/.test(x)); // not a code
    expect(plainEnglish).toEqual([]);
  });
  it("is not guessed at", () => {
    expect(say("kn", "A sentence nobody has translated.")).toBeNull();
    expect(say("hi", "3 waiting. A sentence nobody has translated.")).toBeNull();
    expect(say("en", "A sentence nobody has translated.")).toBe("A sentence nobody has translated.");
  });
});
