/* The browser call page.

Opened as /call it is the officer's: sign in, choose a contact, give out the links.
Opened as /call#<room token> it is one party's: read the notice, join, talk, end.

The token is kept in memory only. It is taken out of the address bar at once, is never
written to storage or the console, and is sent only to this service and to LiveKit.

The language is that of the browser until someone chooses another. The choice is kept in
the address, not in the device. The words are in call-words.js.
*/
"use strict";

const $ = (selector) => document.querySelector(selector);
const SCREENS = ["#sign-in", "#choose", "#desk", "#notice", "#call"];
const USED = "used";
/* ---- The language ---- */

const LANGS = ["en", "kn", "hi"];  // the order of the texts in WORDS, after the English
let lang = [new URLSearchParams(location.search).get("lang"),
            ...navigator.languages.map((each) => each.slice(0, 2)), "en"]
  .find((each) => LANGS.includes(each));

function t(english, values = {}) {
  const words = lang === "en" ? english : WORDS[english]?.[LANGS.indexOf(lang) - 1] || english;
  return words.replace(/\{(\w+)\}/g, (_, name) => values[name]);
}

/* A code or a relation as the service names it: "capture_lost", "lawyer". */
function named(code) {
  const label = code.charAt(0).toUpperCase() + code.slice(1).replaceAll("_", " ");
  return lang !== "en" && WORDS[label] ? t(label) : code;
}

/* A message of ours or of the service. One without a translation is marked as English. */
function said(message) {
  return lang === "en" || WORDS[message] ? t(message)
    : `${t("The service answered in English:")} ${message}`;
}

/* Writes a text so that it can be written again when the language changes. */
function write(element, words) {
  element.words = words;
  element.textContent = words();
}

function speak(next) {
  lang = document.documentElement.lang = $("#language").value = next;
  for (const element of document.querySelectorAll("*")) {
    if (element.words) element.textContent = element.words();
  }
  $("#authority input").placeholder = t("Order number");
}

/* This page's address, with the language if one was chosen. */
function address(hash = "") {
  history.replaceState(null, "", `/call${location.search}${hash}`);
}

const LOST = "The connection was lost. Ask the officer for a new link.";

function show(screen, message = "") {
  for (const each of SCREENS) $(each).hidden = each !== screen;
  write($("#message"), () => said(message));
  $("#message").hidden = !message;
}

function clock(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

async function request(method, path, body, token) {
  const headers = {};
  if (body) headers["content-type"] = "application/json";
  if (token) headers.authorization = `Bearer ${token}`;
  let answer;
  try {
    answer = await fetch(path, {
      method, headers, body: body ? JSON.stringify(body) : undefined, cache: "no-store",
      credentials: token ? "omit" : "same-origin",  // a device never uses an officer's cookie
    });
  } catch {
    throw new Error("The service cannot be reached. Try again.");
  }
  const data = answer.status === 204 ? null : await answer.json().catch(() => null);
  if (!answer.ok) {
    const said = data && typeof data.detail === "string" ? data.detail : "";
    const error = new Error(said || "The request failed. Try again.");
    error.status = answer.status;
    throw error;
  }
  return data;
}

/* ---- The officer ---- */

const desk = { call: null, over: false, last: null, socket: null };
const SIDE = { inmate: "Inmate", outside: "Outside party" };
const MONITORING = {
  private: "Private call. Not recorded, not monitored",
  pending: "Waiting for both people", monitored: "Recorded and monitored",
  unmonitored: "NOT monitored right now", failed: "FAILED. The call is being ended",
  ended: "Ended",
};
const ENDED = {
  ended_by_officer: "Call ended: ended by an officer.", party_left: "Call ended: a person left.",
  expired: "Call ended: the time limit was reached.", room_closed: "Call ended: the room was closed.",
};

function failed(error) {
  if (error.status === 401) signedOut("Your session has ended. Sign in again.");
  else told(error);
}

function signedOut(message = "") {
  leaveDesk();
  show("#sign-in", message);
}

function leaveDesk() {
  desk.call = null;
  if (desk.socket) desk.socket.close();
  $("#lines").replaceChildren();  // no words stay behind for the next person
  for (const side of Object.keys(SIDE)) write($(`#${side}-partial`), () => "");
  address();
}

async function choose() {
  leaveDesk();
  const { contacts } = await request("GET", "/v1/live/contacts");
  $("#choose select").replaceChildren(...contacts.map((c) => {
    const option = new Option();
    write(option, () => t("{number} {name} to {relation}, number ending {end}" +
      (c.private ? " (private)" : ""), { number: c.prisonerNo, name: c.inmateName,
                                         relation: named(c.relation), end: c.phoneEnd }));
    option.contact = c;
    return option;
  }));
  show("#choose", contacts.length ? "" : "No verified contact is registered in this prison.");
  $("#choose button").disabled = !contacts.length;
  chosen();
}

function chosen() {
  const option = $("#choose select").selectedOptions[0];
  const secret = Boolean(option && option.contact.private);
  $("#authority").hidden = secret;
  $("#authority input").required = !secret;
  $("#choose-private").hidden = !secret;
}

async function start() {
  const option = $("#choose select").selectedOptions[0];
  const { inmateId, contactId } = option.contact;
  const body = { inmateId, contactId };
  if (!option.contact.private) body.authorityRef = $("#authority input").value;
  const session = await request("POST", "/v1/live-sessions", body);
  openDesk(session.callId, option.words);
}

/* The call's ID stays in the address, so an officer who reloads can still end the call. */
function openDesk(call, who = () => "") {
  Object.assign(desk, { call, last: null });
  address(`#call=${call}`);
  write($("#desk-who"), who);
  $("#desk-end").hidden = true;
  $("#captions").hidden = true;
  finished(false);
  show("#desk");
  follow().catch((error) => followAgain(call, error));
}

function finished(over) {
  desk.over = over;
  for (const button of document.querySelectorAll("#desk [data-link], #desk [data-open]")) {
    button.disabled = over;
  }
  $('[data-do="end"]').hidden = over;
  $('[data-do="again"]').hidden = !over;
}

/* What happens in the call, from the same events a dashboard reads. Without `after`, only
   what is new: the events and words of earlier calls are not asked for. */
async function follow() {
  const call = desk.call;
  const { ticket } = await request("POST", "/v1/live/ws-tickets");
  if (desk.call !== call) return;
  const after = desk.last === null ? "" : `?after=${desk.last}`;
  const socket = desk.socket = new WebSocket(
    `${location.origin.replace("http", "ws")}/v1/live/events${after}`);
  let turn = Promise.resolve();  // one at a time and in order
  socket.onopen = () => socket.send(JSON.stringify({ type: "auth", ticket }));
  socket.onmessage = ({ data }) => {
    turn = turn.then(async () => {
      if (desk.call !== call) return;
      const event = JSON.parse(data);
      if (event.type === "hello") {
        draw(await request("GET", `/v1/live-sessions/${call}`));
        $("#message").hidden = true;
      } else if (event.callId === call) happened(event);
      if (event.eventId) desk.last = event.eventId;
    }).catch(failed);
  };
  socket.onclose = () => followAgain(call);
}

/* Until it works: the call may be going on while this page cannot see it. */
function followAgain(call, error) {
  if (error) failed(error);  // this leaves the call if the officer's session has ended
  if (desk.call !== call || desk.over) return;
  write($("#monitoring"), () => t("Unknown. Connecting again"));
  setTimeout(() => {
    if (desk.call === call) follow().catch((next) => followAgain(call, next));
  }, 2000);
}

function monitoring(now) {
  write($("#monitoring"), () => MONITORING[now] ? t(MONITORING[now]) : named(now));
}

function draw(session) {
  for (const side of Object.keys(SIDE)) {
    const person = session.participants.find((p) => p.side === side);
    write($(`#${side}-state`),
          () => t(!person ? "Not joined" : person.connected ? "Joined" : "Left"));
  }
  monitoring(session.monitoring);
  $("#captions").hidden = !session.monitored;
  if (session.status === "ended") ended(session.endReason, session.recorded);
}

function ended(reason, recorded) {
  monitoring("ended");
  write($("#desk-end"), () =>
    `${t(ENDED[reason] || "Call ended: {reason}.", { reason: named(reason) })} ` +
    t(recorded ? "The recording is stored." : "There is no recording."));
  $("#desk-end").hidden = false;
  finished(true);
  desk.socket.close();
}

function line(words, spoken) {
  const item = document.createElement("li");
  write(item, words);
  if (spoken) item.lang = spoken;
  $("#lines").append(item);
}

function happened(event) {
  const side = () => t(SIDE[event.channel]);
  const [from, to] = [event.startMs, event.endMs].map((ms) => clock(ms / 1000));
  if (event.type === "session.participant_joined") {
    write($(`#${event.side}-state`), () => t("Joined"));
  } else if (event.type === "session.participant_left") {
    write($(`#${event.side}-state`), () => t("Left"));
  } else if (event.type === "session.status_changed" && event.monitoring) {
    monitoring(event.monitoring);
  } else if (event.type === "session.error") {
    tell(() => t("Problem: {code}", { code: named(event.code) }));
  } else if (event.type === "session.ended") {
    ended(event.reason, event.recorded);
  } else if (event.type === "transcript.partial") {
    write($(`#${event.channel}-partial`), () => `${side()}: ${event.text}`);
  } else if (event.type === "transcript.final") {
    write($(`#${event.channel}-partial`), () => "");
    line(() => `${from} ${side()}: ${event.text}`, event.language);
  } else if (event.type === "transcript.gap") {
    line(() => t("{side}: not transcribed, {from} to {to}", { side: side(), from, to }));
  }
}

async function link(side) {
  const { token } = await request("POST", `/v1/live-sessions/${desk.call}/tokens`,
                                  { role: side });
  return `${location.origin}/call#${token}`;
}

const officerDoes = {
  "sign-out": async () => { await request("POST", "/v1/auth/logout"); signedOut(); },
  "end": async () => { await request("POST", `/v1/live-sessions/${desk.call}/end`); },
  "again": choose,
};

/* ---- The inmate or the outside party ---- */

const party = { token: "", call: null, room: null, joinedAt: 0, talkingAt: 0, timer: 0 };

async function openLink(token) {
  party.token = token;
  try {
    party.call = await request("GET", "/v1/device/call", null, token);
  } catch (error) {
    show("", error.message);
    return;
  }
  const kind = party.call.monitored ? "monitored" : "private";
  const title = party.call.side === "inmate" ? "Call from the prison" : "Call from an inmate";
  write($("#notice-title"), () => t(title));
  for (const text of document.querySelectorAll("[data-notice]")) {
    text.hidden = text.dataset.notice !== kind;
  }
  show("#notice");
  // A device handed over while an officer is signed in on it could act as that officer.
  request("GET", "/v1/auth/me").then(() => told(new Error(
    "An officer is signed in on this browser. Sign out before someone else uses it.")), () => {});
}

async function join() {
  const { Room, RoomEvent, DisconnectReason } = LivekitClient;
  const microphone = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  try {
    // Ask first: a person whose microphone is blocked has not joined anything yet.
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    for (const track of stream.getTracks()) track.stop();
  } catch {
    throw new Error("This page may not use the microphone. Allow it in the browser, " +
                    "then press the button again.");
  }
  if (party.call.monitored) await request("POST", "/v1/device/notice-ack", null, party.token);

  const room = party.room = new Room({ audioCaptureDefaults: microphone });
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind === "audio") $("#call").append(track.attach());
    state();
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => {
    for (const element of track.detach()) element.remove();
    state();
  });
  room.on(RoomEvent.ParticipantConnected, state);
  room.on(RoomEvent.ParticipantDisconnected, state);
  room.on(RoomEvent.Reconnecting, () => { write($("#call-state"), () => t("Reconnecting…")); });
  room.on(RoomEvent.Reconnected, state);
  room.on(RoomEvent.Disconnected, (reason) => {
    if (party.room !== room) return;  // already over
    over(reason === DisconnectReason.ROOM_DELETED ? "The call has ended."
      : reason === DisconnectReason.CLIENT_INITIATED ? "You ended the call."
      : reason === DisconnectReason.DUPLICATE_IDENTITY ? "This call was opened somewhere else."
      : LOST);
  });
  try {
    await room.connect(party.call.url, party.token);
    await room.localParticipant.setMicrophoneEnabled(true);
  } catch {
    if (party.room === room) over(LOST);
    room.disconnect();
    return;
  }
  party.token = "";  // LiveKit renews its own while connected
  party.joinedAt = performance.now();
  const label = party.call.monitored
    ? "This call is recorded and monitored" : "Private call. Not recorded, not monitored";
  write($("#call-label"), () => t(label));
  party.timer = setInterval(tick, 500);
  state();
  tick();
  show("#call");
}

/* The parties hear each other only when both are here and, on a monitored call, while the
   recorder is in the room, so that nothing is said before the recording starts. */
function state() {
  if (!party.room) return;
  const others = [...party.room.remoteParticipants.values()].map((p) => p.identity);
  const other = others.includes(party.call.side === "inmate" ? "outside" : "inmate");
  const sound = document.querySelectorAll("#call audio");
  const recording = !party.call.recorder || others.includes(party.call.recorder);
  const ready = other && sound.length > 0 && recording;
  for (const element of sound) element.muted = !ready;
  if (ready && !party.talkingAt) party.talkingAt = performance.now();
  const now = ready ? "Connected. You can talk."
    : !other ? (party.talkingAt ? "The other person has left." : "Waiting for the other person.")
    : !recording ? "Please wait. The recording is starting."
    : "Please wait. The other person's microphone is starting.";
  write($("#call-state"), () => t(now));
}

function tick() {
  const now = performance.now();
  $("#talked").textContent = clock(party.talkingAt ? (now - party.talkingAt) / 1000 : 0);
  $("#left").textContent = clock(party.call.secondsLeft - (now - party.joinedAt) / 1000);
}

function over(message) {
  clearInterval(party.timer);
  Object.assign(party, { token: "", call: null, room: null, joinedAt: 0, talkingAt: 0 });
  for (const element of document.querySelectorAll("#call audio")) element.remove();
  show("", message);  // nothing of the call stays on the screen
}

const partyDoes = {
  "join": join,
  "refuse": async () => over("You did not join. You can close this page."),
  "leave": async () => party.room.disconnect(),
};

/* ---- Wiring ---- */

/* One press at a time. A failure is shown, and the button works again. */
async function press(button, action, onError) {
  button.disabled = true;
  $("#message").hidden = true;
  try {
    await action();
  } catch (error) {
    onError(error);
  } finally {
    button.disabled = desk.over && Boolean(button.dataset.link || button.dataset.open);
  }
}

function tell(words) {
  write($("#message"), words);
  $("#message").hidden = false;
}

function told(error) {
  tell(() => said(error.message));
}

document.addEventListener("click", (click) => {
  const button = click.target.closest("button[type=button]");
  if (!button) return;
  const { do: action, link: copy, open } = button.dataset;
  if (partyDoes[action]) press(button, partyDoes[action], told);
  else if (officerDoes[action]) press(button, officerDoes[action], failed);
  else if (copy) {
    press(button, async () => {
      await navigator.clipboard.writeText(await link(copy));
      write(button, () => t("Copied. Valid for 2 minutes"));
      setTimeout(() => write(button, () => t("Copy link")), 4000);
    }, failed);
  } else if (open) {
    press(button, async () => { window.open(await link(open), "_blank", "noopener"); }, failed);
  }
});

$("#sign-in").addEventListener("submit", (submit) => {
  submit.preventDefault();
  const form = submit.target;
  press(form.querySelector("button"), async () => {
    const body = { staffNo: form.staffNo.value, password: form.password.value };
    form.password.value = "";
    await request("POST", "/v1/auth/login", body);
    await choose();
  }, told);
});

$("#choose").addEventListener("submit", (submit) => {
  submit.preventDefault();
  press(submit.target.querySelector("button"), start, failed);
});

$("#choose select").addEventListener("change", chosen);

$("#language").addEventListener("change", (change) => {
  history.replaceState(null, "", `/call?lang=${change.target.value}${location.hash}`);
  speak(change.target.value);
});

function opened() {
  const hash = location.hash.slice(1);
  if (hash === USED) show("", "This link has been used. Ask the officer for a new one.");
  else if (hash.startsWith("call=")) openDesk(hash.slice(5));
  else if (hash) {
    address(`#${USED}`);  // not left in the address bar
    openLink(hash);
  } else {
    choose().catch((error) => signedOut(error.status === 401 ? "" : error.message));
  }
}

window.addEventListener("hashchange", () => location.reload());  // another link, same tab
for (const element of document.querySelectorAll("[data-t]")) {
  const english = element.textContent.replace(/\s+/g, " ").trim();
  element.words = () => t(english);
}
speak(lang);
opened();
