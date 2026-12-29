import { ApiError, Http, need } from "@/api/http";
import { RealDevice } from "@/api/device";

const answer = (status: number, body: unknown) => ({ ok: status < 400, status, text: async () => (body === null ? "" : JSON.stringify(body)) });
const fetchMock = jest.fn();
beforeEach(() => { fetchMock.mockReset(); global.fetch = fetchMock as never; });
const http = () => new Http("http://x", () => ({ a: "b" }), 50, 1);

test("a server's error keeps its status, words and code", async () => {
  fetchMock.mockResolvedValue(answer(409, { detail: "Busy", code: "already_in_call" }));
  await expect(http().ask("/p")).rejects.toMatchObject({ status: 409, message: "Busy", code: "already_in_call" });
});
test("a list of validation errors is not shown as an object", async () => {
  fetchMock.mockResolvedValue(answer(422, { detail: [{ loc: ["body", "pin"], msg: "x" }] }));
  await expect(http().ask("/p")).rejects.toMatchObject({ message: "The request failed. Try again." });
});
test("only a request marked as safe is repeated, and no more than twice", async () => {
  fetchMock.mockRejectedValue(new TypeError("network"));
  await expect(http().ask("/p", { method: "POST", body: {} })).rejects.toMatchObject({ status: 0 });
  expect(fetchMock).toHaveBeenCalledTimes(1);
  await expect(http().ask("/p", { repeat: true })).rejects.toMatchObject({ status: 0 });
  expect(fetchMock).toHaveBeenCalledTimes(4);
});
test("a refusal is never repeated", async () => {
  fetchMock.mockResolvedValue(answer(403, { detail: "No" }));
  await expect(http().ask("/p", { repeat: true })).rejects.toBeInstanceOf(ApiError);
  expect(fetchMock).toHaveBeenCalledTimes(1);
});
test("a request that takes too long is stopped", async () => {
  fetchMock.mockImplementation((_: string, o: RequestInit) => new Promise((_ok, no) => o.signal!.addEventListener("abort", () => no(new Error("aborted")))));
  await expect(http().ask("/p")).rejects.toMatchObject({ code: "timeout" });
});
test("an answer without a needed field, or not JSON, is an error", async () => {
  expect(() => need({ a: undefined as unknown as string }, "a")).toThrow(ApiError);
  fetchMock.mockResolvedValue({ ok: true, status: 200, text: async () => "<html>" });
  await expect(http().ask("/p")).rejects.toMatchObject({ code: "unreadable" });
});
test("the session token goes in a header only, and signing out forgets it even if the server fails", async () => {
  const api = new RealDevice("http://x");
  api.use({ deviceId: "d", deviceKey: "k", deviceName: "n" });
  fetchMock.mockResolvedValueOnce(answer(200, { sessionToken: "secret", expiresInSeconds: 9, contacts: [] }));
  await api.signIn("P", "1234");
  fetchMock.mockResolvedValueOnce(answer(500, { detail: "x" }));
  await expect(api.signOut()).rejects.toBeInstanceOf(ApiError);
  expect(fetchMock.mock.calls[1][1].headers.authorization).toBe("Bearer secret");
  expect(fetchMock.mock.calls.every(([url]) => !String(url).includes("secret"))).toBe(true);
  fetchMock.mockResolvedValueOnce(answer(401, {}));
  await expect(api.status("c")).rejects.toMatchObject({ status: 401 });
  expect(fetchMock.mock.calls[2][1].headers.authorization).toBeUndefined();
});
