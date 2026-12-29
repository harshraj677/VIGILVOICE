# The browser call page

`call.html`, `call.css`, `call.js` and `call-words.js` are ours. There is no build step.

The page is in English, Kannada and Hindi. A text in `call.html` with `data-t`, or in `t("…")` in `call.js`,
must be in `call-words.js`, and must read as in the dashboard if that has it too. The notice, and the buttons to
join and to end a call, always stand in all three languages. **No speaker has checked the words yet.**

`livekit-client.umd.js` is LiveKit's browser client, **unchanged**, version 2.26.3,
Apache-2.0 (`livekit-client.LICENSE`). It is kept here so that the page loads nothing
from another site.

- Source: `https://registry.npmjs.org/livekit-client/-/livekit-client-2.26.3.tgz`, file
  `package/dist/livekit-client.umd.js`
- npm integrity of the archive, checked on 29 December 2026:
  `sha512-KCSbg8+TLPjTMmGRs2orkpnqigpRheJO6l/gBmhjYDfUj6owe2uRi8T9eRUdKpen4uQ5u/Qb+9sZ8ckEvtJ39g==`
- SHA-256 of the file: `d82d9d2075fd0b0dfb28d3f00f2e6149932f2f04289f00c29f0bbb18cc246eac`

To update it: check the archive against npm's integrity value, copy the file and the
licence, and change the hash here and in `tests/test_call_page.py`.
