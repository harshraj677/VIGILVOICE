// The fixed words of a report in Kannada, by their English. English stays in the components, so
// a screen reads as before, and the type of `t` refuses a phrase that has no Kannada here.
// WRITTEN BY A MACHINE AND NOT YET CHECKED BY A PERSON WHO SPEAKS KANNADA.

export type Lang = "en" | "kn";
export const LANGS: readonly (readonly [Lang, string])[] = [["en", "English"], ["kn", "ಕನ್ನಡ"]];

export const KN = {
  // Severity, category, status
  Critical: "ಅತಿ ಗಂಭೀರ", High: "ಹೆಚ್ಚು", Medium: "ಮಧ್ಯಮ", Low: "ಕಡಿಮೆ",
  "Possible threat": "ಸಂಭವನೀಯ ಬೆದರಿಕೆ", "Possible abuse": "ಸಂಭವನೀಯ ನಿಂದನೆ", "Possible coercion": "ಸಂಭವನೀಯ ಬಲವಂತ ಅಥವಾ ಒತ್ತಡ",
  "Possible planned violence": "ಸಂಭವನೀಯ ಯೋಜಿತ ಹಿಂಸೆ", "Possible escape planning": "ತಪ್ಪಿಸಿಕೊಳ್ಳುವ ಸಂಭವನೀಯ ಯೋಜನೆ",
  "Possible prohibited activity": "ಸಂಭವನೀಯ ನಿಷಿದ್ಧ ಚಟುವಟಿಕೆ", "Possible distress, check on wellbeing": "ಸಂಭವನೀಯ ಸಂಕಷ್ಟ, ಯೋಗಕ್ಷೇಮ ಪರಿಶೀಲಿಸಿ",
  "Help requested": "ಸಹಾಯ ಕೋರಲಾಗಿದೆ", Other: "ಇತರೆ",
  Threat: "ಬೆದರಿಕೆ", Abuse: "ನಿಂದನೆ", Coercion: "ಬಲವಂತ ಅಥವಾ ಒತ್ತಡ", "Planned violence": "ಯೋಜಿತ ಹಿಂಸೆ", "Escape planning": "ತಪ್ಪಿಸಿಕೊಳ್ಳುವ ಯೋಜನೆ",
  "Prohibited activity": "ನಿಷಿದ್ಧ ಚಟುವಟಿಕೆ", Distress: "ಸಂಕಷ್ಟ", "Help request": "ಸಹಾಯದ ಕೋರಿಕೆ",
  New: "ಹೊಸದು", Acknowledged: "ಸ್ವೀಕರಿಸಲಾಗಿದೆ", "Under review": "ಪರಿಶೀಲನೆಯಲ್ಲಿದೆ", Escalated: "ಮೇಲಧಿಕಾರಿಗೆ ಕಳುಹಿಸಲಾಗಿದೆ", Resolved: "ಇತ್ಯರ್ಥವಾಗಿದೆ",
  "Dismissed as false alarm": "ತಪ್ಪು ಎಚ್ಚರಿಕೆ ಎಂದು ಮುಚ್ಚಲಾಗಿದೆ", "Pending review": "ಪರಿಶೀಲನೆಗೆ ಬಾಕಿ", Reviewed: "ಪರಿಶೀಲಿಸಲಾಗಿದೆ",
  "AI finding, not verified": "AI ಪತ್ತೆ, ಪರಿಶೀಲಿಸಿಲ್ಲ", "Officer decision": "ಅಧಿಕಾರಿಯ ನಿರ್ಧಾರ",
  Prisoner: "ಕೈದಿ", "Outside party": "ಹೊರಗಿನ ವ್ಯಕ್ತಿ", "Speaker not identified": "ಮಾತನಾಡಿದವರು ಗುರುತಾಗಿಲ್ಲ", "Language not identified": "ಭಾಷೆ ಗುರುತಾಗಿಲ್ಲ",

  // The language itself
  "Report language": "ವರದಿಯ ಭಾಷೆ",
  "Show the English original too": "ಇಂಗ್ಲಿಷ್ ಮೂಲವನ್ನೂ ತೋರಿಸಿ",
  "Translated by machine from the English report. It can be wrong. The original words of the call decide.": "ಇಂಗ್ಲಿಷ್ ವರದಿಯಿಂದ ಯಂತ್ರ ಮಾಡಿದ ಅನುವಾದ. ಇದರಲ್ಲಿ ತಪ್ಪುಗಳಿರಬಹುದು. ಕರೆಯ ಮೂಲ ಪದಗಳೇ ಅಂತಿಮ.",
  "Loading the Kannada text": "ಕನ್ನಡ ಪಠ್ಯವನ್ನು ತೆರೆಯಲಾಗುತ್ತಿದೆ",
  "The Kannada translation is being made. Until then the English original is shown, marked as such.": "ಕನ್ನಡ ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ. ಅಲ್ಲಿಯವರೆಗೆ ಇಂಗ್ಲಿಷ್ ಮೂಲವನ್ನು ಗುರುತಿನೊಂದಿಗೆ ತೋರಿಸಲಾಗಿದೆ.",
  "This is taking longer than usual. The translation service may not be running.": "ಇದು ಸಾಮಾನ್ಯಕ್ಕಿಂತ ಹೆಚ್ಚು ಸಮಯ ತೆಗೆದುಕೊಳ್ಳುತ್ತಿದೆ. ಅನುವಾದ ಸೇವೆ ಚಾಲನೆಯಲ್ಲಿ ಇಲ್ಲದಿರಬಹುದು.",
  "Translation unavailable. The original report is shown.": "ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ. ಮೂಲ ವರದಿಯನ್ನು ತೋರಿಸಲಾಗಿದೆ.",
  "Some texts have no translation. They are shown in the original and marked.": "ಕೆಲವು ಪಠ್ಯಗಳಿಗೆ ಅನುವಾದ ಇಲ್ಲ. ಅವುಗಳನ್ನು ಮೂಲ ಭಾಷೆಯಲ್ಲಿ, ಗುರುತಿನೊಂದಿಗೆ ತೋರಿಸಲಾಗಿದೆ.",
  "Today's limit of the translation service is spent.": "ಅನುವಾದ ಸೇವೆಯ ಇಂದಿನ ಮಿತಿ ಮುಗಿದಿದೆ.",
  "The translation service is busy. Try again in a minute.": "ಅನುವಾದ ಸೇವೆ ಈಗ ಕಾರ್ಯನಿರತವಾಗಿದೆ. ಒಂದು ನಿಮಿಷದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
  "The translation service refuses the system's key or settings. Tell an administrator.": "ಅನುವಾದ ಸೇವೆ ವ್ಯವಸ್ಥೆಯ ಕೀ ಅಥವಾ ಸೆಟ್ಟಿಂಗ್‌ಗಳನ್ನು ಒಪ್ಪುತ್ತಿಲ್ಲ. ನಿರ್ವಾಹಕರಿಗೆ ತಿಳಿಸಿ.",
  "The translation service did not answer.": "ಅನುವಾದ ಸೇವೆಯಿಂದ ಉತ್ತರ ಬಂದಿಲ್ಲ.",
  "The translation did not pass the checks on its meaning.": "ಅನುವಾದವು ಅರ್ಥದ ಪರಿಶೀಲನೆಯಲ್ಲಿ ತೇರ್ಗಡೆಯಾಗಿಲ್ಲ.",
  "Try again": "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ",
  "Translation unavailable": "ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ", "Being translated": "ಅನುವಾದವಾಗುತ್ತಿದೆ", "Not translated yet": "ಇನ್ನೂ ಅನುವಾದವಾಗಿಲ್ಲ",
  "Original in English": "ಇಂಗ್ಲಿಷ್ ಮೂಲ", "translation uncertain": "ಅನುವಾದ ಖಚಿತವಿಲ್ಲ",

  // The report
  "Conversation intelligence report": "ಸಂಭಾಷಣೆಯ ಗುಪ್ತಚರ ವರದಿ",
  "Written by AI from a machine transcript. It can be wrong. It is not proof, and an officer decides.": "ಯಂತ್ರ ಸಿದ್ಧಪಡಿಸಿದ ಪ್ರತಿಲಿಪಿಯಿಂದ AI ಬರೆದ ವರದಿ. ಇದರಲ್ಲಿ ತಪ್ಪುಗಳಿರಬಹುದು. ಇದು ಸಾಕ್ಷ್ಯವಲ್ಲ, ನಿರ್ಧಾರ ಅಧಿಕಾರಿಯದು.",
  "Analyse again": "ಮತ್ತೆ ವಿಶ್ಲೇಷಿಸಿ", Print: "ಮುದ್ರಿಸಿ",
  "Overall risk, provisional": "ಒಟ್ಟಾರೆ ಅಪಾಯ, ತಾತ್ಕಾಲಿಕ", "No open concern": "ಬಾಕಿ ಇರುವ ಆತಂಕ ಇಲ್ಲ", "Not assessed": "ಮೌಲ್ಯಮಾಪನ ಮಾಡಿಲ್ಲ",
  "What happened in the conversation": "ಸಂಭಾಷಣೆಯಲ್ಲಿ ಏನಾಯಿತು",
  "A private call is never analysed.": "ಖಾಸಗಿ ಕರೆಯನ್ನು ಎಂದಿಗೂ ವಿಶ್ಲೇಷಿಸಲಾಗುವುದಿಲ್ಲ.",
  "The analysis has not started. It begins when the transcript is finished.": "ವಿಶ್ಲೇಷಣೆ ಪ್ರಾರಂಭವಾಗಿಲ್ಲ. ಪ್ರತಿಲಿಪಿ ಪೂರ್ಣವಾದಾಗ ಅದು ಪ್ರಾರಂಭವಾಗುತ್ತದೆ.",
  "The analysis is running. This page updates by itself.": "ವಿಶ್ಲೇಷಣೆ ನಡೆಯುತ್ತಿದೆ. ಈ ಪುಟ ತಾನಾಗಿಯೇ ನವೀಕರಣಗೊಳ್ಳುತ್ತದೆ.",
  "This call was analysed before summaries and translations existed. Analyse it again to get them.": "ಸಾರಾಂಶ ಮತ್ತು ಅನುವಾದಗಳ ಸೌಲಭ್ಯ ಬರುವ ಮೊದಲು ಈ ಕರೆಯನ್ನು ವಿಶ್ಲೇಷಿಸಲಾಗಿದೆ. ಅವುಗಳಿಗಾಗಿ ಮತ್ತೆ ವಿಶ್ಲೇಷಿಸಿ.",
  "The analysis wrote no summary.": "ವಿಶ್ಲೇಷಣೆ ಸಾರಾಂಶ ಬರೆದಿಲ್ಲ.",
  "{time} long": "ಅವಧಿ {time}", "What was found": "ಏನು ಪತ್ತೆಯಾಗಿದೆ",
  Evidence: "ಪುರಾವೆ", "({n} finding, most severe first)": "({n} ಪತ್ತೆ, ಅತಿ ಗಂಭೀರವಾದುದು ಮೊದಲು)", "({n} findings, most severe first)": "({n} ಪತ್ತೆಗಳು, ಅತಿ ಗಂಭೀರವಾದುದು ಮೊದಲು)",
  "Other alerts from this call": "ಈ ಕರೆಯ ಇತರ ಎಚ್ಚರಿಕೆಗಳು",
  "Limits and checks": "ಮಿತಿಗಳು ಮತ್ತು ಪರಿಶೀಲನೆಗಳು", "Limits of this transcript and analysis": "ಈ ಪ್ರತಿಲಿಪಿ ಮತ್ತು ವಿಶ್ಲೇಷಣೆಯ ಮಿತಿಗಳು",
  "None was noted. Machine transcripts can still mishear words, names and languages.": "ಯಾವುದನ್ನೂ ಗುರುತಿಸಿಲ್ಲ. ಆದರೂ ಯಂತ್ರದ ಪ್ರತಿಲಿಪಿಯು ಪದಗಳು, ಹೆಸರುಗಳು ಮತ್ತು ಭಾಷೆಗಳನ್ನು ತಪ್ಪಾಗಿ ಕೇಳಿಸಿಕೊಂಡಿರಬಹುದು.",
  "Before anyone relies on it": "ಇದನ್ನು ಅವಲಂಬಿಸುವ ಮೊದಲು",

  // One finding
  "The same words were also flagged as: {list}. Each has its own alert and decision.": "ಇದೇ ಪದಗಳನ್ನು ಹೀಗೂ ಗುರುತಿಸಲಾಗಿದೆ: {list}. ಪ್ರತಿಯೊಂದಕ್ಕೂ ಪ್ರತ್ಯೇಕ ಎಚ್ಚರಿಕೆ ಮತ್ತು ನಿರ್ಧಾರ ಇದೆ.",
  "Not found again by the newest analysis of the whole call. It stays open until an officer decides.": "ಇಡೀ ಕರೆಯ ಇತ್ತೀಚಿನ ವಿಶ್ಲೇಷಣೆಯಲ್ಲಿ ಮತ್ತೆ ಕಂಡುಬಂದಿಲ್ಲ. ಅಧಿಕಾರಿ ನಿರ್ಧರಿಸುವವರೆಗೆ ಇದು ತೆರೆದಿರುತ್ತದೆ.",
  "Not found again by the newest analysis": "ಇತ್ತೀಚಿನ ವಿಶ್ಲೇಷಣೆಯಲ್ಲಿ ಮತ್ತೆ ಕಂಡುಬಂದಿಲ್ಲ",
  "{from} to {to}": "{from} ರಿಂದ {to}", "time of these words": "ಈ ಪದಗಳ ಸಮಯ", "time of the whole line": "ಇಡೀ ಸಾಲಿನ ಸಮಯ", "estimated time of the whole line": "ಇಡೀ ಸಾಲಿನ ಅಂದಾಜು ಸಮಯ",
  "Original words, {language}": "ಮೂಲ ಪದಗಳು, {language}", "In English, by machine": "ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ, ಯಂತ್ರ ಅನುವಾದ", "In Kannada, by machine": "ಕನ್ನಡದಲ್ಲಿ, ಯಂತ್ರ ಅನುವಾದ",
  uncertain: "ಖಚಿತವಿಲ್ಲ", "machine translation": "ಯಂತ್ರ ಅನುವಾದ", "no translation yet": "ಇನ್ನೂ ಅನುವಾದ ಇಲ್ಲ", "{language}. There is no translation yet.": "{language}. ಇನ್ನೂ ಅನುವಾದ ಇಲ್ಲ.",
  "at {time}": "ಸಮಯ {time}", "Select to hear it.": "ಆಲಿಸಲು ಆರಿಸಿ.", "AI finding": "AI ಪತ್ತೆ", Play: "ಆಲಿಸಿ",
  "Play evidence": "ಪುರಾವೆ ಆಲಿಸಿ", "In transcript": "ಪ್ರತಿಲಿಪಿಯಲ್ಲಿ ನೋಡಿ",
  "Why the AI flagged it": "AI ಇದನ್ನು ಏಕೆ ಗುರುತಿಸಿತು", "How it could be innocent": "ಇದು ಹೇಗೆ ನಿರಪಾಯಕಾರಿ ಆಗಿರಬಹುದು", "How serious it may be": "ಇದು ಎಷ್ಟು ಗಂಭೀರವಾಗಿರಬಹುದು",
  Said: "ಹೇಳಿದ ರೀತಿ", Detail: "ವಿವರ", "How soon": "ಎಷ್ಟು ಬೇಗ", "Time mentioned": "ಹೇಳಿದ ಸಮಯ", "Who or what is named": "ಹೆಸರಿಸಿದ ವ್ಯಕ್ತಿ ಅಥವಾ ವಸ್ತು", "AI certainty": "AI ಖಚಿತತೆ",
  "In plain words": "ನೇರ ಮಾತುಗಳಲ್ಲಿ", "Only implied": "ಪರೋಕ್ಷವಾಗಿ ಮಾತ್ರ", "Could mean something else": "ಬೇರೆ ಅರ್ಥ ಇರಬಹುದು",
  "Names who, where, when or how": "ಯಾರು, ಎಲ್ಲಿ, ಯಾವಾಗ ಅಥವಾ ಹೇಗೆ ಎಂದು ಹೇಳುತ್ತದೆ", "Some detail": "ಸ್ವಲ್ಪ ವಿವರ", None: "ಯಾವುದೂ ಇಲ್ಲ",
  "Within a day": "ಒಂದು ದಿನದೊಳಗೆ", "At a later time": "ನಂತರದ ಸಮಯದಲ್ಲಿ", "No time given": "ಸಮಯ ಹೇಳಿಲ್ಲ", "None noted": "ಗುರುತಿಸಿಲ್ಲ",
  "What is uncertain": "ಯಾವುದು ಖಚಿತವಿಲ್ಲ", "The AI named nothing. The transcript can still be wrong.": "AI ಏನನ್ನೂ ಹೇಳಿಲ್ಲ. ಆದರೂ ಪ್ರತಿಲಿಪಿ ತಪ್ಪಾಗಿರಬಹುದು.", "What to check": "ಏನನ್ನು ಪರಿಶೀಲಿಸಬೇಕು",
  "Officer review": "ಅಧಿಕಾರಿಯ ಪರಿಶೀಲನೆ", "With {name}": "{name} ಅವರ ಬಳಿ", "Nobody has it yet": "ಇನ್ನೂ ಯಾರೂ ತೆಗೆದುಕೊಂಡಿಲ್ಲ", "Open the alert and its history": "ಎಚ್ಚರಿಕೆ ಮತ್ತು ಅದರ ಇತಿಹಾಸ ತೆರೆಯಿರಿ",
  "I have read this evidence": "ನಾನು ಈ ಪುರಾವೆಯನ್ನು ಓದಿದ್ದೇನೆ",
  "An officer confirmed that this needs attention": "ಇದಕ್ಕೆ ಗಮನ ಬೇಕು ಎಂದು ಅಧಿಕಾರಿ ದೃಢಪಡಿಸಿದ್ದಾರೆ", "An officer could not tell from the evidence": "ಪುರಾವೆಯಿಂದ ಅಧಿಕಾರಿಗೆ ನಿರ್ಧರಿಸಲು ಆಗಲಿಲ್ಲ",
  "An officer called this a false alarm": "ಅಧಿಕಾರಿ ಇದನ್ನು ತಪ್ಪು ಎಚ್ಚರಿಕೆ ಎಂದಿದ್ದಾರೆ",
  "Where the findings are in the call": "ಕರೆಯಲ್ಲಿ ಪತ್ತೆಗಳು ಎಲ್ಲಿವೆ",

  // An alert
  "Someone on a live call pressed the help button at {time}. Check on the person.": "ನೇರ ಕರೆಯಲ್ಲಿದ್ದ ಒಬ್ಬರು {time} ಕ್ಕೆ ಸಹಾಯ ಗುಂಡಿ ಒತ್ತಿದ್ದಾರೆ. ಆ ವ್ಯಕ್ತಿಯನ್ನು ವಿಚಾರಿಸಿ.",
  "From {from} to {to} in call {call}. Raised {time}.": "ಕರೆ {call}, {from} ರಿಂದ {to}. ಎಚ್ಚರಿಕೆ ನೀಡಿದ ಸಮಯ: {time}.",
  "Open the full transcript at this evidence": "ಈ ಪುರಾವೆಯ ಸ್ಥಳದಲ್ಲಿ ಪೂರ್ಣ ಪ್ರತಿಲಿಪಿ ತೆರೆಯಿರಿ", "Open the live call": "ನೇರ ಕರೆ ತೆರೆಯಿರಿ",
  "Officer confirmed the concern": "ಅಧಿಕಾರಿ ಆತಂಕವನ್ನು ದೃಢಪಡಿಸಿದ್ದಾರೆ", "Officer could not tell": "ಅಧಿಕಾರಿಗೆ ನಿರ್ಧರಿಸಲು ಆಗಲಿಲ್ಲ", "Officer dismissed as a false alarm": "ಅಧಿಕಾರಿ ತಪ್ಪು ಎಚ್ಚರಿಕೆ ಎಂದು ಮುಚ್ಚಿದ್ದಾರೆ",
  "What the AI noticed": "AI ಗಮನಿಸಿದ್ದು", "Why it was flagged": "ಇದನ್ನು ಏಕೆ ಗುರುತಿಸಲಾಗಿದೆ",
  "The AI gave no innocent reading. Consider one yourself.": "AI ನಿರಪಾಯಕಾರಿ ಅರ್ಥವನ್ನು ನೀಡಿಲ್ಲ. ನೀವೇ ಒಂದನ್ನು ಯೋಚಿಸಿ.",
  Explicit: "ನೇರವಾಗಿ", Implied: "ಪರೋಕ್ಷವಾಗಿ", Unclear: "ಅಸ್ಪಷ್ಟ", Some: "ಸ್ವಲ್ಪ", "Specific detail": "ನಿರ್ದಿಷ್ಟ ವಿವರ",
  "Heard from": "ಮಾತನಾಡಿದವರು", Languages: "ಭಾಷೆಗಳು", "Not identified": "ಗುರುತಾಗಿಲ್ಲ", Model: "AI ಮಾದರಿ", "Uncertain:": "ಖಚಿತವಿಲ್ಲ:",
  "Part of this call was not transcribed, so words that change the meaning may be missing.": "ಈ ಕರೆಯ ಒಂದು ಭಾಗದ ಪ್ರತಿಲಿಪಿ ಆಗಿಲ್ಲ, ಆದ್ದರಿಂದ ಅರ್ಥವನ್ನು ಬದಲಾಯಿಸುವ ಪದಗಳು ಕಾಣೆಯಾಗಿರಬಹುದು.",
  "The exact words from the machine transcript, with the lines around them. Opening it is recorded.": "ಯಂತ್ರದ ಪ್ರತಿಲಿಪಿಯ ನಿಖರ ಪದಗಳು, ಅಕ್ಕಪಕ್ಕದ ಸಾಲುಗಳೊಂದಿಗೆ. ಇದನ್ನು ತೆರೆಯುವುದು ದಾಖಲಾಗುತ್ತದೆ.",
  "Read again": "ಮತ್ತೆ ಓದಿ", "Open evidence": "ಪುರಾವೆ ತೆರೆಯಿರಿ",
  "This finding has grown since you opened it. Read the evidence again.": "ನೀವು ತೆರೆದ ನಂತರ ಈ ಪತ್ತೆಗೆ ಹೊಸ ಪದಗಳು ಸೇರಿವೆ. ಪುರಾವೆಯನ್ನು ಮತ್ತೆ ಓದಿ.",
  "≈ marks an estimated time.": "≈ ಎಂದರೆ ಅಂದಾಜು ಸಮಯ.", "Your decision": "ನಿಮ್ಮ ನಿರ್ಧಾರ", Incidents: "ಘಟನೆಗಳು", "Incident {id}": "ಘಟನೆ {id}", History: "ಇತಿಹಾಸ",
  "Why:": "ಕಾರಣ:",

  // The transcript, whose lines are never translated
  Transcript: "ಮೂಲ ಪ್ರತಿಲಿಪಿ", "Machine transcript. It can mishear words, names and languages; check the audio before relying on it.": "ಯಂತ್ರದ ಪ್ರತಿಲಿಪಿ. ಪದಗಳು, ಹೆಸರುಗಳು ಮತ್ತು ಭಾಷೆಗಳು ತಪ್ಪಾಗಿರಬಹುದು; ಅವಲಂಬಿಸುವ ಮೊದಲು ಧ್ವನಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
  "Times marked ≈ are estimates: the speech service gave none.": "≈ ಗುರುತಿನ ಸಮಯಗಳು ಅಂದಾಜು: ಧ್ವನಿ ಸೇವೆ ಸಮಯ ನೀಡಿಲ್ಲ.",
  "Marked words are the AI's exact quotes.": "ಗುರುತಿಸಿದ ಪದಗಳು AI ಉಲ್ಲೇಖಿಸಿದ ನಿಖರ ಪದಗಳು.", "Select one to hear it.": "ಆಲಿಸಲು ಒಂದನ್ನು ಆರಿಸಿ.",
  "The lines are the original words of the call and are not translated.": "ಸಾಲುಗಳು ಕರೆಯ ಮೂಲ ಪದಗಳು, ಅವುಗಳನ್ನು ಅನುವಾದಿಸಿಲ್ಲ.",
} as const;
export type Phrase = keyof typeof KN;
export type Values = Record<string, string | number>;

const fill = (text: string, values?: Values) => (values ? text.replace(/\{(\w+)\}/g, (all, k: string) => String(values[k] ?? all)) : text);
/** A phrase of the screen. English is the phrase itself. */
export const phrase = (lang: Lang, p: Phrase, values?: Values) => fill(lang === "kn" ? KN[p] : p, values);
/** A label that comes from a list, such as a category. tests/i18n.test.ts checks that each has its Kannada. */
export const label = (lang: Lang, english: string) => (lang === "kn" && Object.hasOwn(KN, english) ? KN[english as Phrase] : english);
/** Mostly Kannada letters: needs no Kannada translation. The same rule as the backend's. */
export function inKannada(text: string): boolean {
  const letters = text.match(/[\p{L}\p{M}]/gu) ?? [];
  return letters.filter((c) => c >= "\u0c80" && c <= "\u0cff").length * 2 > letters.length || !letters.length;
}

/** The answer of /report/translation: the Kannada by the exact English words, and quotes by their place. */
export interface Kannada { text: string; uncertain: boolean; fixed?: boolean }
export interface ReportKannada {
  state: "ready" | "waiting" | "missing" | "partial" | "unavailable"; reason: string | null; not_translated: number;
  texts: Record<string, Kannada>; quotes: { segment_id: string; start: number; end: number; text: string; uncertain: boolean }[];
}
export const textIn = (k: ReportKannada | null, english: string): Kannada | null =>
  (k && Object.hasOwn(k.texts, english) ? k.texts[english]! : null);
export const quoteIn = (k: ReportKannada | null, segmentId: string, mark: { start: number; end: number } | null | undefined): Kannada | null =>
  k?.quotes.find((q) => mark && q.segment_id === segmentId && q.start === mark.start && q.end === mark.end) ?? null;
/** Why there is no translation, from the backend's code. */
export function reasonFor(code: string | null): Phrase {
  if (!code) return "The translation did not pass the checks on its meaning.";
  if (code === "limit_spent" || code.endsWith(":day")) return "Today's limit of the translation service is spent.";
  if (code.includes("rate")) return "The translation service is busy. Try again in a minute.";
  if (/setup|^auth|^model/.test(code)) return "The translation service refuses the system's key or settings. Tell an administrator.";
  return "The translation service did not answer.";
}
