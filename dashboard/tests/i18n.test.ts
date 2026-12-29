import { describe, expect, it } from "vitest";
import { ALERT_STATUSES, FINDING_CATEGORIES, SEVERITIES } from "@/lib/api/types";
import { assessmentLabel, categoryLabel, categoryShort, languageLabel, severityLabel, sideLabel, statusLabel, timeSpan, words } from "@/lib/format";
import { KN, inKannada, label, phrase, quoteIn, reasonFor, textIn, type Phrase, type ReportKannada } from "@/lib/i18n";

const kannada = /[\u0c80-\u0cff]/;
const slots = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();

describe("the fixed Kannada of a report", () => {
  it("is Kannada, keeps every placeholder and has no letters of another Indian script", () => {
    for (const [en, kn] of Object.entries(KN)) {
      expect(kn, en).toMatch(kannada);
      expect(slots(kn), en).toEqual(slots(en));
      expect(kn, en).not.toMatch(/[\u0900-\u0963\u0966-\u097f\u0b80-\u0c7f\u0d00-\u0d7f]/);
      expect(kn, en).toBe(kn.normalize("NFC"));
    }
  });
  it("has every category, severity, status, side and answer that a report can show", () => {
    const shown = [
      ...[...FINDING_CATEGORIES, "help_request"].flatMap((c) => [categoryLabel(c), categoryShort(c)]), ...SEVERITIES.map(severityLabel),
      ...[...ALERT_STATUSES, "pending_review", "reviewed"].map(statusLabel), ...["inmate", "outside", null].map(sideLabel),
      ...["confirmed", "unclear", "false_alarm"].map(assessmentLabel), ...["low", "medium", "high", "none", "some", "explicit", "implied", "unclear"].map(words),
    ];
    for (const s of shown) { expect(label("kn", s), s).toMatch(kannada); expect(label("en", s)).toBe(s); }
  });
  it("tells the severities apart", () => {
    expect(new Set(SEVERITIES.map((s) => label("kn", severityLabel(s)))).size).toBe(4);
  });
  it("keeps denials and doubts", () => {
    for (const p of ["It is not proof"] as const) expect(Object.entries(KN).find(([en]) => en.includes(p))![1]).toMatch(/ಸಾಕ್ಷ್ಯವಲ್ಲ/);
    for (const p of ["Possible threat", "Possible escape planning"] as const) expect(KN[p]).toMatch(/ಸಂಭವನೀಯ/);
    expect(KN["AI finding, not verified"]).toMatch(/ಿಲ್ಲ$/);
    expect(KN["Could mean something else"]).toMatch(/ಬಹುದು$/);
  });
  it("leaves English exactly as it was", () => {
    expect(phrase("en", "{from} to {to}", { from: "0:03", to: "0:05" })).toBe("0:03 to 0:05");
    expect(phrase("en", "Print")).toBe("Print");
  });
});

describe("a report in Kannada", () => {
  const k: ReportKannada = {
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
  it("needs no Kannada for words in Kannada letters", () => {
    expect(inKannada("statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ")).toBe(true); // mixed, but mostly Kannada
    expect(inKannada("If he gives a statement, ಸರಿ ಇರಲ್ಲ")).toBe(false);
    expect(inKannada("ನಿನ್ನ ಕೈ ಮುರಿಯುತ್ತೇನೆ")).toBe(true);
    expect(inKannada("मार देंगे")).toBe(false);
    expect(inKannada("")).toBe(true);
  });
  it("shows the same times in both languages", () => {
    for (const w of [{ startMs: 3000, endMs: 5000, timing: "word" }, { startMs: 61_000, endMs: 61_400, timing: "estimated" }]) {
      const digits = (s: string) => s.match(/≈|\d+:\d+/g);
      expect(digits(timeSpan(w, "kn"))).toEqual(digits(timeSpan(w)));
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
