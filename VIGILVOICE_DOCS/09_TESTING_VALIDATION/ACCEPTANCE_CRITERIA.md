# Acceptance criteria

*Specification: Section 11.*

| Test | Do this | It passes when | Stage | Result |
|---|---|---|---|---|
| T1 | Upload a 12 minute recording | Transcript appears, original hash unchanged | 2 | Not run |
| T2 | Run 20 scripted calls, 10 of them harmless but heated | Every alert has a real quote and a time within 5 seconds | 3 | Not run |
| T3 | Search a Kannada word and an English word | Correct call and position returned | 2 | Not run |
| T4 | Call from the app to a phone | Both hear the notice before audio is captured | 5, 7 | Not run |
| T5 | Speak for 12 minutes without stopping | No frames lost when the session changes at 9 minutes | 5 | Not run |
| T6 | Speak a scripted distress line | Alert on the dashboard within 10 seconds of the words ending | 5 | Not run |
| T7 | Kannada, English and mixed versions of one script | Same category for all three | 3 | Not run |
| T8 | Close an alert without playing it | Refused | 4 | Not run |
| T9 | Open all ten screens in each role | Only permitted data shown | 1, 6 | Not run |
| T10 | Call a privileged contact | No recording, no segments, no request to Gemini | 7 | Passed in stage 5 with two browsers and synthetic sound. Not run with the app |
| T11 | Read another prison's call by changing the ID | Not found, and logged | 1 | Not run |
| T12 | Mark alerts and complete a blind sample | False alarm and miss estimates update | 6 | Not run |

The 10 second and 5 second limits are targets. Measure them and report the real figures.

## Notes

- **T2 does not test for missed calls.** It passes even if detection finds nothing. Also record how many of the 10 concerning calls were found.
- **T10 should also be run in stage 5** with the browser page. It protects the most important rule in the project.
- **T12 has no stage in the specification.** Stage 6 is proposed.
- **T11 cannot pass** until [G12](../PROJECT_STATUS.md#known-gaps-in-the-specification) is fixed.
