# Mobile app tasks

**Stage 7. Done when T4 and T10 pass on a device.** Start only when stages 1 to 6 work.

*29 December: both apps are built and tested in a browser, not on Android. A box is ticked only if nothing is left to do. See [the report](MODULE_07_FINAL_REPORT.md). The Android build and all device tests (APP-01, APP-09, APP-11 to APP-15) wait for the teammate's backend updates.*

- [ ] APP-01 React Native project for Android with LiveKit audio (code and bundle done; not yet built or run on Android)
- [ ] APP-02 Start screen with prisoner number and PIN (screen done; the backend has no device sign-in)
- [x] APP-03 Contact list with private calls marked
- [ ] APP-04 Notice, shown and spoken, with a separate version for private calls (done in a browser; wording needs approval)
- [x] APP-05 Call screen with timer, status, help and end
- [ ] APP-06 Reconnect for 20 seconds, then end (built; the network must really be cut on a device)
- [x] APP-07 Clear all data after every call
- [ ] APP-08 Kannada, English and Hindi text and audio (built; needs review by native speakers and voices on the device)
- [ ] APP-09 Lock-task mode on a test device (not started: needs an enrolled device)
- [x] APP-10 Help button
- [x] APP-16 Officer app: alerts, acknowledgement, incidents and live updates, in a browser

## Tests

- [ ] APP-11 T4 and T10 on the device
- [ ] APP-12 Nothing from the last user can be found after a call (passed in a browser; not on a device)
- [ ] APP-13 Turn off the network for 10 seconds, then for 30 seconds (only simulated in a browser)
- [ ] APP-14 Try to leave the app using buttons, gestures and notifications
- [ ] APP-15 Stop the app during a call. The server ends it (**failed** on this branch. Fixed on `feature/live-audio`; repeat after the merge)

The device endpoints are shared with the browser call page in stage 5, so most server work will already be done.
