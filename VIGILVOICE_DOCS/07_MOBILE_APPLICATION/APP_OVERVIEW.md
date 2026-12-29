# Mobile app overview

*Specification: Sections 1 and 4.*

A React Native app for Android that lets a prisoner call an approved contact. It runs only on a fixed device that belongs to the department.

It is **not** an app for prisoners' own phones. The Model Prisons Act bans prisoners from possessing or using mobile phones (s. 41).

The brief does not ask for an app. It comes last, in stage 7, and replaces the browser page from stage 5. If time runs short, keep the browser page.

## Screens

| Screen | Content |
|---|---|
| Start | Prisoner number and PIN. Nothing from the last user |
| Choose a contact | "ಯಾರಿಗೆ ಕರೆ ಮಾಡಬೇಕು? Who do you want to call?" Approved contacts, last four digits, calls left this week |
| Notice | "This call will be recorded." Call and Go back buttons |
| In call | Contact, time, "Recorded and monitored", time left, "I need help now", End call |

The advocate is marked "Private call, not monitored" in the contact list.

## Notice text

> **This call will be recorded.** It will be checked by computer. Prison officers may listen. The other person will hear this message too. To speak privately to your lawyer, go back and choose Advocate.

This is sample wording. The department must approve the final text, and a native speaker must review the Kannada.

A private call needs a different notice. Telling someone that their lawyer's call is recorded would be false and could stop them from speaking freely.

## Related documents

- [Mobile app requirements](APP_REQUIREMENTS.md)
- [Calling workflow](CALLING_WORKFLOW.md)
- [LiveKit in the app](LIVEKIT_INTEGRATION.md)
- [Mobile app tasks](DEVELOPMENT_TASKS.md)
