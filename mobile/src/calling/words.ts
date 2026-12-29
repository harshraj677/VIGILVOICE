// PROPOSED wording. The department must approve it, and native speakers must review the
// Hindi and Kannada, before anyone in custody sees or hears it.
import type { EndReason, Problem } from "./call";

export const LANGUAGES = { en: ["English", "en-IN"], hi: ["हिन्दी", "hi-IN"], kn: ["ಕನ್ನಡ", "kn-IN"] } as const;
export type Lang = keyof typeof LANGUAGES;

const en = {
  start: "Start", number: "Prisoner number", pin: "PIN", signIn: "Sign in", erase: "Erase", checking: "Checking…",
  badPin: "The number or PIN is not right. Try again, or ask an officer.", locked: "Too many attempts. Ask an officer.",
  offline: "The service cannot be reached. Ask an officer.", removed: "This device is no longer registered. Ask an officer.",
  idle: "You were signed out because the screen was not used.", expired: "Your time to choose has ended. Sign in again.",
  who: "Who do you want to call?", noContacts: "You have no approved contacts. Ask an officer.", number4: "Number ending",
  private: "Private call, not monitored", recorded: "Recorded and monitored", signOut: "Sign out",
  ready: "The service can be reached", notReady: "The service cannot be reached",
  helpHere: "Get help", helpTitle: "Do you need help?", helpNow: "Speak to the officer near you. This device can alert the duty officer only during a call.", close: "Close",
  preparing: "Preparing the call…", again: "Try again", back: "Go back", call: "Call", listen: "Hear this again", wait: "Listen to the message first…",
  noticeTitle: "This call will be recorded", notice: "This call will be recorded. It will be checked by computer. Prison officers may listen. The other person will hear this message too. To speak privately to your lawyer, go back and choose Advocate.",
  privateTitle: "This is a private call", privateNotice: "This is a private call to your lawyer. It is not recorded and nobody listens. The help button still works.",
  mic: "When you press Call, this device will ask to use the microphone. It is on only during the call.",
  calling: "Calling…", waitingOther: "Waiting for the other person to join", left: "The other person has left",
  muteEnds: "A recorded call ends if the microphone stays off for some seconds.", hold: "Do not speak yet. Your microphone turns on when the server confirms monitoring.", monitored: "Recorded and monitored. You can speak.", unknown: "Monitoring is not confirmed. Please stop speaking.",
  reconnecting: "The connection was lost. Trying again…", good: "Connection good", poor: "Connection weak", lost: "Connection lost",
  micOn: "Microphone on", micOff: "Microphone off", mute: "Mute", unmute: "Unmute", loud: "Loudspeaker", away: "The microphone was turned off because the app left the screen. Press Unmute to speak.", micLost: "The microphone stopped. Press Unmute to allow it again.",
  timeLeft: "Time left", oneMinute: "One minute left", end: "End call", ending: "Ending the call…",
  help: "I need help now", helpAsk: "Alert the duty officer?", helpAskText: "This tells the duty officer that you need help. The call continues.", helpYes: "Yes, alert the officer", helpNo: "No",
  helpSending: "Sending…", helpSent: "The server has recorded your request and alerted the duty officer.", helpFailed: "The request was NOT sent. Try again, or call out to an officer.",
  ended: "Call ended", talked: "You were connected for", notConnected: "You were not connected.", unconfirmed: "The server has not confirmed the end of the call. Tell an officer.", done: "Finish", clears: "This screen clears by itself.",
};
export type Words = typeof en;

const hi: Words = {
  start: "शुरू", number: "कैदी संख्या", pin: "पिन", signIn: "आगे बढ़ें", erase: "मिटाएँ", checking: "जाँच हो रही है…",
  badPin: "संख्या या पिन सही नहीं है। फिर कोशिश करें, या अधिकारी से पूछें।", locked: "बहुत बार कोशिश हुई। अधिकारी से पूछें।",
  offline: "सेवा से संपर्क नहीं हो रहा। अधिकारी से पूछें।", removed: "यह उपकरण अब पंजीकृत नहीं है। अधिकारी से पूछें।",
  idle: "स्क्रीन का उपयोग नहीं हुआ, इसलिए आपको बाहर कर दिया गया।", expired: "समय समाप्त हो गया। फिर से शुरू करें।",
  who: "आप किसे फ़ोन करना चाहते हैं?", noContacts: "आपका कोई स्वीकृत संपर्क नहीं है। अधिकारी से पूछें।", number4: "नंबर के अंतिम अंक",
  private: "निजी कॉल, निगरानी नहीं", recorded: "रिकॉर्ड और निगरानी", signOut: "बाहर निकलें",
  ready: "सेवा उपलब्ध है", notReady: "सेवा से संपर्क नहीं हो रहा",
  helpHere: "मदद", helpTitle: "क्या आपको मदद चाहिए?", helpNow: "पास के अधिकारी से बात करें। यह उपकरण केवल कॉल के दौरान ही ड्यूटी अधिकारी को सूचना दे सकता है।", close: "बंद करें",
  preparing: "कॉल तैयार हो रही है…", again: "फिर कोशिश करें", back: "वापस जाएँ", call: "कॉल करें", listen: "फिर से सुनें", wait: "पहले संदेश सुनें…",
  noticeTitle: "यह कॉल रिकॉर्ड होगी", notice: "यह कॉल रिकॉर्ड होगी। कंप्यूटर इसकी जाँच करेगा। जेल अधिकारी इसे सुन सकते हैं। दूसरा व्यक्ति भी यह संदेश सुनेगा। अपने वकील से निजी बात करने के लिए, वापस जाएँ और वकील चुनें।",
  privateTitle: "यह निजी कॉल है", privateNotice: "यह आपके वकील के साथ निजी कॉल है। यह रिकॉर्ड नहीं होती और कोई नहीं सुनता। मदद का बटन काम करता है।",
  mic: "कॉल दबाने पर यह उपकरण माइक्रोफ़ोन की अनुमति माँगेगा। माइक्रोफ़ोन केवल कॉल के दौरान चालू रहता है।",
  calling: "कॉल लग रही है…", waitingOther: "दूसरे व्यक्ति की प्रतीक्षा है", left: "दूसरा व्यक्ति चला गया",
  muteEnds: "माइक्रोफ़ोन कुछ सेकंड बंद रहने पर रिकॉर्ड होने वाली कॉल समाप्त हो जाती है।", hold: "अभी न बोलें। सर्वर की पुष्टि होने पर आपका माइक्रोफ़ोन चालू होगा।", monitored: "रिकॉर्ड और निगरानी चालू है। अब आप बोल सकते हैं।", unknown: "निगरानी की पुष्टि नहीं है। कृपया बोलना रोकें।",
  reconnecting: "संपर्क टूट गया। फिर कोशिश हो रही है…", good: "संपर्क अच्छा है", poor: "संपर्क कमज़ोर है", lost: "संपर्क टूट गया",
  micOn: "माइक्रोफ़ोन चालू", micOff: "माइक्रोफ़ोन बंद", mute: "आवाज़ बंद करें", unmute: "आवाज़ चालू करें", loud: "लाउडस्पीकर", away: "ऐप स्क्रीन से हटा, इसलिए माइक्रोफ़ोन बंद हो गया। बोलने के लिए आवाज़ चालू करें।", micLost: "माइक्रोफ़ोन रुक गया। फिर अनुमति देने के लिए आवाज़ चालू करें।",
  timeLeft: "बचा समय", oneMinute: "एक मिनट बचा है", end: "कॉल समाप्त करें", ending: "कॉल समाप्त हो रही है…",
  help: "मुझे अभी मदद चाहिए", helpAsk: "ड्यूटी अधिकारी को बुलाएँ?", helpAskText: "इससे ड्यूटी अधिकारी को पता चलेगा कि आपको मदद चाहिए। कॉल चलती रहेगी।", helpYes: "हाँ, अधिकारी को बताएँ", helpNo: "नहीं",
  helpSending: "भेजा जा रहा है…", helpSent: "सर्वर ने आपका अनुरोध दर्ज किया और ड्यूटी अधिकारी को सूचना दी।", helpFailed: "अनुरोध नहीं भेजा गया। फिर कोशिश करें, या अधिकारी को आवाज़ दें।",
  ended: "कॉल समाप्त", talked: "कॉल की अवधि", notConnected: "कॉल नहीं जुड़ी।", unconfirmed: "सर्वर ने कॉल समाप्त होने की पुष्टि नहीं की। अधिकारी को बताएँ।", done: "समाप्त", clears: "यह स्क्रीन अपने आप साफ़ हो जाएगी।",
};
const kn: Words = {
  start: "ಪ್ರಾರಂಭ", number: "ಕೈದಿ ಸಂಖ್ಯೆ", pin: "ಪಿನ್", signIn: "ಮುಂದುವರಿಯಿರಿ", erase: "ಅಳಿಸಿ", checking: "ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…",
  badPin: "ಸಂಖ್ಯೆ ಅಥವಾ ಪಿನ್ ಸರಿಯಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.", locked: "ಹಲವು ಬಾರಿ ಪ್ರಯತ್ನಿಸಲಾಗಿದೆ. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.",
  offline: "ಸೇವೆ ಸಂಪರ್ಕಕ್ಕೆ ಸಿಗುತ್ತಿಲ್ಲ. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.", removed: "ಈ ಸಾಧನ ಈಗ ನೋಂದಾಯಿತವಾಗಿಲ್ಲ. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.",
  idle: "ಪರದೆಯನ್ನು ಬಳಸದ ಕಾರಣ ನಿಮ್ಮನ್ನು ಹೊರಗೆ ಕಳುಹಿಸಲಾಗಿದೆ.", expired: "ಸಮಯ ಮುಗಿದಿದೆ. ಮತ್ತೆ ಪ್ರಾರಂಭಿಸಿ.",
  who: "ಯಾರಿಗೆ ಕರೆ ಮಾಡಬೇಕು?", noContacts: "ನಿಮಗೆ ಅನುಮೋದಿತ ಸಂಪರ್ಕಗಳಿಲ್ಲ. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.", number4: "ಸಂಖ್ಯೆಯ ಕೊನೆಯ ಅಂಕಿಗಳು",
  private: "ಖಾಸಗಿ ಕರೆ, ಮೇಲ್ವಿಚಾರಣೆ ಇಲ್ಲ", recorded: "ರೆಕಾರ್ಡ್ ಮತ್ತು ಮೇಲ್ವಿಚಾರಣೆ", signOut: "ಹೊರಬನ್ನಿ",
  ready: "ಸೇವೆ ಲಭ್ಯವಿದೆ", notReady: "ಸೇವೆ ಸಂಪರ್ಕಕ್ಕೆ ಸಿಗುತ್ತಿಲ್ಲ",
  helpHere: "ಸಹಾಯ", helpTitle: "ನಿಮಗೆ ಸಹಾಯ ಬೇಕೇ?", helpNow: "ಹತ್ತಿರದ ಅಧಿಕಾರಿಯೊಂದಿಗೆ ಮಾತನಾಡಿ. ಈ ಸಾಧನ ಕರೆಯ ಸಮಯದಲ್ಲಿ ಮಾತ್ರ ಕರ್ತವ್ಯದ ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಬಲ್ಲದು.", close: "ಮುಚ್ಚಿ",
  preparing: "ಕರೆ ಸಿದ್ಧವಾಗುತ್ತಿದೆ…", again: "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ", back: "ಹಿಂದೆ ಹೋಗಿ", call: "ಕರೆ ಮಾಡಿ", listen: "ಮತ್ತೆ ಕೇಳಿ", wait: "ಮೊದಲು ಸಂದೇಶವನ್ನು ಕೇಳಿ…",
  noticeTitle: "ಈ ಕರೆ ರೆಕಾರ್ಡ್ ಆಗುತ್ತದೆ", notice: "ಈ ಕರೆ ರೆಕಾರ್ಡ್ ಆಗುತ್ತದೆ. ಕಂಪ್ಯೂಟರ್ ಇದನ್ನು ಪರಿಶೀಲಿಸುತ್ತದೆ. ಜೈಲು ಅಧಿಕಾರಿಗಳು ಕೇಳಬಹುದು. ಇನ್ನೊಬ್ಬ ವ್ಯಕ್ತಿಯೂ ಈ ಸಂದೇಶವನ್ನು ಕೇಳುತ್ತಾರೆ. ನಿಮ್ಮ ವಕೀಲರೊಂದಿಗೆ ಖಾಸಗಿಯಾಗಿ ಮಾತನಾಡಲು, ಹಿಂದೆ ಹೋಗಿ ವಕೀಲರನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
  privateTitle: "ಇದು ಖಾಸಗಿ ಕರೆ", privateNotice: "ಇದು ನಿಮ್ಮ ವಕೀಲರೊಂದಿಗಿನ ಖಾಸಗಿ ಕರೆ. ಇದು ರೆಕಾರ್ಡ್ ಆಗುವುದಿಲ್ಲ, ಯಾರೂ ಕೇಳುವುದಿಲ್ಲ. ಸಹಾಯದ ಬಟನ್ ಕೆಲಸ ಮಾಡುತ್ತದೆ.",
  mic: "ಕರೆ ಮಾಡಿ ಒತ್ತಿದಾಗ ಈ ಸಾಧನ ಮೈಕ್ರೊಫೋನ್ ಅನುಮತಿ ಕೇಳುತ್ತದೆ. ಅದು ಕರೆಯ ಸಮಯದಲ್ಲಿ ಮಾತ್ರ ಆನ್ ಇರುತ್ತದೆ.",
  calling: "ಕರೆ ಮಾಡಲಾಗುತ್ತಿದೆ…", waitingOther: "ಇನ್ನೊಬ್ಬ ವ್ಯಕ್ತಿಗಾಗಿ ಕಾಯಲಾಗುತ್ತಿದೆ", left: "ಇನ್ನೊಬ್ಬ ವ್ಯಕ್ತಿ ಹೊರಟಿದ್ದಾರೆ",
  muteEnds: "ಮೈಕ್ರೊಫೋನ್ ಕೆಲವು ಸೆಕೆಂಡು ಆಫ್ ಇದ್ದರೆ ರೆಕಾರ್ಡ್ ಆಗುವ ಕರೆ ಮುಗಿಯುತ್ತದೆ.", hold: "ಈಗಲೇ ಮಾತನಾಡಬೇಡಿ. ಸರ್ವರ್ ದೃಢೀಕರಿಸಿದಾಗ ನಿಮ್ಮ ಮೈಕ್ರೊಫೋನ್ ಆನ್ ಆಗುತ್ತದೆ.", monitored: "ರೆಕಾರ್ಡ್ ಮತ್ತು ಮೇಲ್ವಿಚಾರಣೆ ಆಗುತ್ತಿದೆ. ಈಗ ಮಾತನಾಡಬಹುದು.", unknown: "ಮೇಲ್ವಿಚಾರಣೆ ದೃಢಪಟ್ಟಿಲ್ಲ. ದಯವಿಟ್ಟು ಮಾತು ನಿಲ್ಲಿಸಿ.",
  reconnecting: "ಸಂಪರ್ಕ ಕಡಿದಿದೆ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಲಾಗುತ್ತಿದೆ…", good: "ಸಂಪರ್ಕ ಚೆನ್ನಾಗಿದೆ", poor: "ಸಂಪರ್ಕ ದುರ್ಬಲವಾಗಿದೆ", lost: "ಸಂಪರ್ಕ ಕಡಿದಿದೆ",
  micOn: "ಮೈಕ್ರೊಫೋನ್ ಆನ್", micOff: "ಮೈಕ್ರೊಫೋನ್ ಆಫ್", mute: "ಧ್ವನಿ ನಿಲ್ಲಿಸಿ", unmute: "ಧ್ವನಿ ಆನ್ ಮಾಡಿ", loud: "ಲೌಡ್‌ಸ್ಪೀಕರ್", away: "ಆ್ಯಪ್ ಪರದೆಯಿಂದ ಹೋದ ಕಾರಣ ಮೈಕ್ರೊಫೋನ್ ಆಫ್ ಆಗಿದೆ. ಮಾತನಾಡಲು ಧ್ವನಿ ಆನ್ ಮಾಡಿ.", micLost: "ಮೈಕ್ರೊಫೋನ್ ನಿಂತಿದೆ. ಮತ್ತೆ ಅನುಮತಿಸಲು ಧ್ವನಿ ಆನ್ ಮಾಡಿ.",
  timeLeft: "ಉಳಿದ ಸಮಯ", oneMinute: "ಒಂದು ನಿಮಿಷ ಉಳಿದಿದೆ", end: "ಕರೆ ಮುಗಿಸಿ", ending: "ಕರೆ ಮುಗಿಯುತ್ತಿದೆ…",
  help: "ನನಗೆ ಈಗಲೇ ಸಹಾಯ ಬೇಕು", helpAsk: "ಕರ್ತವ್ಯದ ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಬೇಕೇ?", helpAskText: "ನಿಮಗೆ ಸಹಾಯ ಬೇಕೆಂದು ಕರ್ತವ್ಯದ ಅಧಿಕಾರಿಗೆ ತಿಳಿಯುತ್ತದೆ. ಕರೆ ಮುಂದುವರಿಯುತ್ತದೆ.", helpYes: "ಹೌದು, ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಿ", helpNo: "ಬೇಡ",
  helpSending: "ಕಳುಹಿಸಲಾಗುತ್ತಿದೆ…", helpSent: "ಸರ್ವರ್ ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ದಾಖಲಿಸಿ ಕರ್ತವ್ಯದ ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಿದೆ.", helpFailed: "ವಿನಂತಿ ಕಳುಹಿಸಲಾಗಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಅಧಿಕಾರಿಯನ್ನು ಕೂಗಿ ಕರೆಯಿರಿ.",
  ended: "ಕರೆ ಮುಗಿದಿದೆ", talked: "ಕರೆಯ ಅವಧಿ", notConnected: "ಕರೆ ಸಂಪರ್ಕಗೊಳ್ಳಲಿಲ್ಲ.", unconfirmed: "ಕರೆ ಮುಗಿದಿದೆ ಎಂದು ಸರ್ವರ್ ದೃಢೀಕರಿಸಿಲ್ಲ. ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಿ.", done: "ಮುಗಿಸಿ", clears: "ಈ ಪರದೆ ತಾನಾಗಿಯೇ ಖಾಲಿಯಾಗುತ್ತದೆ.",
};
export const WORDS: Record<Lang, Words> = { en, hi, kn };

const RELATIONS: Record<string, [string, string, string]> = {
  advocate: ["Advocate", "वकील", "ವಕೀಲರು"], lawyer: ["Advocate", "वकील", "ವಕೀಲರು"],
  mother: ["Mother", "माँ", "ತಾಯಿ"], father: ["Father", "पिता", "ತಂದೆ"], wife: ["Wife", "पत्नी", "ಹೆಂಡತಿ"], husband: ["Husband", "पति", "ಗಂಡ"],
  brother: ["Brother", "भाई", "ಸಹೋದರ"], sister: ["Sister", "बहन", "ಸಹೋದರಿ"], son: ["Son", "बेटा", "ಮಗ"], daughter: ["Daughter", "बेटी", "ಮಗಳು"],
};
/** The contract gives a relation, not a name. An unknown one is shown as it came. */
export function relation(value: string, lang: Lang): string {
  const known = RELATIONS[value.toLowerCase()];
  return known ? known[lang === "en" ? 0 : lang === "hi" ? 1 : 2] : value.charAt(0).toUpperCase() + value.slice(1);
}
export const PROBLEMS: Record<Problem, [string, string, string]> = {
  mic: ["The microphone was not allowed, so you cannot call. Press Call and allow it, or ask an officer.", "माइक्रोफ़ोन की अनुमति नहीं मिली, इसलिए कॉल नहीं हो सकती। कॉल दबाकर अनुमति दें, या अधिकारी से पूछें।", "ಮೈಕ್ರೊಫೋನ್ ಅನುಮತಿ ಸಿಗಲಿಲ್ಲ, ಆದ್ದರಿಂದ ಕರೆ ಮಾಡಲಾಗದು. ಕರೆ ಮಾಡಿ ಒತ್ತಿ ಅನುಮತಿಸಿ, ಅಥವಾ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."],
  connect: ["The call did not connect. Try again, or ask an officer.", "कॉल नहीं जुड़ी। फिर कोशिश करें, या अधिकारी से पूछें।", "ಕರೆ ಸಂಪರ್ಕಗೊಳ್ಳಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."],
  refused: ["This call cannot be made. Ask an officer.", "यह कॉल नहीं हो सकती। अधिकारी से पूछें।", "ಈ ಕರೆ ಮಾಡಲಾಗದು. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."],
  busy: ["You already have an open call. Ask an officer.", "आपकी एक कॉल पहले से चालू है। अधिकारी से पूछें।", "ನಿಮ್ಮ ಒಂದು ಕರೆ ಈಗಾಗಲೇ ತೆರೆದಿದೆ. ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."],
  unavailable: ["Calls are not available now. Try again, or ask an officer.", "अभी कॉल उपलब्ध नहीं है। फिर कोशिश करें, या अधिकारी से पूछें।", "ಈಗ ಕರೆ ಲಭ್ಯವಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."],
};
export const REASONS: Record<EndReason, [string, string, string]> = {
  you: ["You ended the call.", "आपने कॉल समाप्त की।", "ನೀವು ಕರೆ ಮುಗಿಸಿದ್ದೀರಿ."],
  other_left: ["The other person left the call.", "दूसरे व्यक्ति ने कॉल छोड़ दी।", "ಇನ್ನೊಬ್ಬ ವ್ಯಕ್ತಿ ಕರೆ ಬಿಟ್ಟಿದ್ದಾರೆ."],
  network: ["The connection was lost.", "संपर्क टूट गया।", "ಸಂಪರ್ಕ ಕಡಿದಿದೆ."],
  time: ["The time for this call is over.", "इस कॉल का समय समाप्त हो गया।", "ಈ ಕರೆಯ ಸಮಯ ಮುಗಿದಿದೆ."],
  session: ["Your session has ended.", "आपका सत्र समाप्त हो गया।", "ನಿಮ್ಮ ಅವಧಿ ಮುಗಿದಿದೆ."],
  monitoring: ["The call was ended because monitoring stopped.", "निगरानी रुकने के कारण कॉल समाप्त की गई।", "ಮೇಲ್ವಿಚಾರಣೆ ನಿಂತ ಕಾರಣ ಕರೆ ಮುಗಿಸಲಾಗಿದೆ."],
  server: ["The call was ended by the service.", "सेवा ने कॉल समाप्त की।", "ಸೇವೆಯು ಕರೆಯನ್ನು ಮುಗಿಸಿದೆ."],
};
export const pick = (three: [string, string, string], lang: Lang) => three[lang === "en" ? 0 : lang === "hi" ? 1 : 2];
