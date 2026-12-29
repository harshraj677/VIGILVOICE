import { act, fireEvent, render, screen } from "@testing-library/react-native";
import * as Speech from "expo-speech";
import { DEMO, DemoDevice } from "@/api/device.demo";
import { ApiError } from "@/api/http";
import { CallingApp } from "@/calling/CallingApp";
import { WORDS } from "@/calling/words";
import { DemoMedia } from "@/media/demo";
import { deviceStore } from "@/store";

jest.mock("@/media/livekit", () => ({ LiveKitMedia: class {} }));
jest.mock("expo-keep-awake", () => ({ activateKeepAwakeAsync: async () => {}, deactivateKeepAwake: async () => {} }));
jest.mock("expo-crypto", () => ({ randomUUID: () => "11111111-1111-4111-8111-111111111111" }));
jest.mock("expo-speech", () => ({ speak: jest.fn(), stop: jest.fn(async () => {}) }));
jest.mock("@/store", () => { let d: unknown = null; return { deviceStore: { read: async () => d, save: jest.fn(async (x) => { d = x; }), clear: async () => { d = null; } } }; });

const w = WORDS.en;
const run = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
const press = async (name: string | RegExp) => { await fireEvent.press(screen.getByRole("button", { name })); await run(1000); };
beforeEach(() => { jest.useFakeTimers(); jest.mocked(Speech.speak).mockImplementation((_t, o) => { o?.onStart?.(); setTimeout(() => (o?.onDone as () => void)?.(), 100); }); });
afterEach(() => jest.useRealTimers());

async function signIn(api = new DemoDevice(), media = new DemoMedia()) {
  await deviceStore.save({ deviceId: "demo", deviceKey: "demo", deviceName: "d" });
  await render(<CallingApp api={api} media={media} />);
  await run(10);
  await press("English");
  await fireEvent.changeText(screen.getByLabelText(w.number), DEMO.prisonerNo);
  for (const n of DEMO.pin) await fireEvent.press(screen.getByRole("button", { name: n }));
  await press(w.signIn);
}

test("registers once, refuses a wrong code, and keeps only the device's own key", async () => {
  await deviceStore.clear();
  await render(<CallingApp api={new DemoDevice()} media={new DemoMedia()} />);
  await run(10);
  await fireEvent.changeText(screen.getByLabelText("Device code"), "00000000");
  await press("Register");
  expect(screen.getByText("That code is not valid.")).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText("Device code"), DEMO.code);
  await press("Register");
  expect(screen.getByLabelText(WORDS.kn.number)).toBeTruthy();
  expect(deviceStore.save).toHaveBeenLastCalledWith({ deviceId: "demo", deviceKey: "demo", deviceName: "Demo device" });
});
test("a whole call: contacts, notice first, call, help, end, and a blank start", async () => {
  await signIn();
  expect(screen.getByText("Mother")).toBeTruthy();
  expect(screen.getByText(w.private)).toBeTruthy();
  expect(screen.queryByText(/demo-1/)).toBeNull();
  jest.mocked(Speech.speak).mockImplementation((_t, o) => { o?.onStart?.(); setTimeout(() => (o?.onDone as () => void)?.(), 5000); });
  await press(/Mother/);
  expect(screen.getByTestId("notice")).toHaveTextContent(w.notice);
  expect(screen.getByRole("button", { name: w.wait })).toBeDisabled();
  await run(5000);
  await press(w.call);
  expect(screen.getByTestId("monitoring")).toHaveTextContent(w.hold);
  await run(8000);
  expect(screen.getByTestId("monitoring")).toHaveTextContent(w.monitored);
  await press(w.mute);
  expect(screen.getByTestId("monitoring")).toHaveTextContent(w.recorded);
  await press(w.unmute);
  await press(w.help);
  await press(w.helpYes);
  expect(screen.getByTestId("help")).toHaveTextContent(w.helpSent);
  await press(w.end);
  expect(screen.getByTestId("reason")).toHaveTextContent("You ended the call.");
  await run(20_000);
  expect(screen.queryByText("Mother")).toBeNull();
  expect(screen.getByLabelText(WORDS.kn.number).props.value).toBe("");
});
test("a private call never says that it is recorded", async () => {
  await signIn();
  await press(/Advocate/);
  expect(screen.getByTestId("notice")).toHaveTextContent(w.privateNotice);
  await press(w.call);
  await run(8000);
  expect(screen.getByTestId("monitoring")).toHaveTextContent(w.private);
  expect(screen.queryByText(w.monitored)).toBeNull();
});
test("the notice follows the server, even when the contact list said otherwise", async () => {
  const api = new DemoDevice();
  const real = api.call.bind(api);
  api.call = async (id) => ({ ...(await real(id)), monitored: true });
  await signIn(api);
  await press(/Advocate/);
  expect(screen.getByTestId("notice")).toHaveTextContent(w.notice);
});
test("going back from the notice returns to the contacts, and ends the call on the server", async () => {
  const api = new DemoDevice();
  const end = jest.spyOn(api, "end");
  await signIn(api);
  await press(/Mother/);
  await press(w.back);
  expect(end).toHaveBeenCalledWith("demo-call");
  expect(screen.getByRole("button", { name: /Mother/ })).toBeTruthy();
  expect(screen.queryByText(w.ended)).toBeNull();
});
test("a wrong PIN is cleared and says nothing about which part was wrong", async () => {
  const api = new DemoDevice();
  api.signIn = async () => { throw new ApiError(401, "x", "sign_in_refused"); };
  await signIn(api);
  expect(screen.getByTestId("problem")).toHaveTextContent(w.badPin);
  expect(screen.getByLabelText(w.pin).props.value).toBe("");
});
test("nobody at the screen for two minutes: signed out", async () => {
  await signIn();
  await run(121_000);
  expect(screen.queryByText("Mother")).toBeNull();
  expect(screen.getByTestId("problem")).toHaveTextContent(WORDS.kn.idle);
});
test("a device that cannot read aloud still lets the person read and call", async () => {
  await signIn();
  jest.mocked(Speech.speak).mockImplementation(() => {});
  await press(/Mother/);
  expect(screen.getByRole("button", { name: w.wait })).toBeDisabled();
  await run(4000);
  expect(screen.getByRole("button", { name: w.call })).toBeEnabled();
});
test("every language has every text", () => {
  for (const lang of ["hi", "kn"] as const) {
    expect(Object.keys(WORDS[lang])).toEqual(Object.keys(w));
    for (const [key, text] of Object.entries(WORDS[lang])) expect([key, text.length > 0]).toEqual([key, true]);
  }
});
