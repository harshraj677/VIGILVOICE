"""A real headless Chrome or Edge for tests, driven over the DevTools protocol.

Its microphone is a WAV file, never the computer's own. Each browser has a new, empty
profile, so nothing of the person using this computer is read or changed.
"""

import asyncio
import json
import os
import shutil
import subprocess
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

PLACES = [Path(root) / where
          for root in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""))
          if root for where in ("Google/Chrome/Application/chrome.exe",
                                "Microsoft/Edge/Application/msedge.exe")]
PLACES += [Path("/Applications") / where for where in (  # macOS
    "Google Chrome.app/Contents/MacOS/Google Chrome",
    "Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]


def installed() -> list[str]:
    """Up to two different browsers."""
    found = [str(p) for p in PLACES if p.exists()]
    found += [p for name in ("google-chrome", "chromium", "microsoft-edge")
              if (p := shutil.which(name))]
    return found[:2]


class Tab:
    """One page, and everything it complained about."""

    def __init__(self, socket: ClientConnection) -> None:
        self.socket, self.count = socket, 0
        self.answers: dict[int, asyncio.Future[Any]] = {}
        self.problems: list[str] = []
        self.reading = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for raw in self.socket:
            message = json.loads(raw)
            if "id" in message:
                self.answers.pop(message["id"]).set_result(message)
            elif message["method"] == "Runtime.exceptionThrown":
                self.problems.append(json.dumps(message["params"]["exceptionDetails"])[:400])
            elif message["method"] == "Log.entryAdded":
                entry = message["params"]["entry"]
                if entry["level"] in ("error", "warning"):
                    self.problems.append(f"{entry['text']} {entry.get('url', '')}"[:400])

    async def command(self, method: str, **params: Any) -> dict[str, Any]:
        self.count += 1
        answer = self.answers[self.count] = asyncio.get_running_loop().create_future()
        await self.socket.send(json.dumps({"id": self.count, "method": method, "params": params}))
        message = await asyncio.wait_for(answer, 20)
        if "error" in message:
            raise RuntimeError(f"{method}: {message['error']}")
        result: dict[str, Any] = message["result"]
        return result

    async def js(self, code: str) -> Any:
        """Run code in the page as if a person had just clicked something."""
        got = await self.command("Runtime.evaluate", expression=code, awaitPromise=True,
                                 returnByValue=True, userGesture=True)
        if "exceptionDetails" in got:
            raise RuntimeError(json.dumps(got["exceptionDetails"])[:600])
        return got["result"].get("value")

    async def open(self, url: str) -> None:
        await self.command("Page.navigate", url=url)

    async def seen(self, selector: str) -> str:
        """The text of an element a person can see now, or nothing."""
        text = await self.js(f"""(() => {{ const e = document.querySelector({json.dumps(selector)});
            return e && e.checkVisibility() ? e.innerText : ""; }})()""")
        return str(text)

    async def until(self, selector: str, text: str, seconds: float = 20) -> str:
        """Wait until the page shows `text` in that element."""
        shown = ""
        try:
            async with asyncio.timeout(seconds):
                while text not in shown or not shown:
                    await asyncio.sleep(0.1)
                    shown = await self.seen(selector)
        except TimeoutError:
            page = await self.js("document.body.innerText")
            raise AssertionError(f"no {text!r} in {selector} but {shown!r}. The page: {page!r}. "
                                 f"Problems: {self.problems}") from None
        return shown

    async def click(self, selector: str) -> None:
        """A real mouse press at the middle of the element, once it stands still: a banner that
        arrives moves everything below it."""
        await self.until(selector, "")
        found = f"""(async () => {{ let was = "";
            for (let i = 0; ; i++) {{
                const e = document.querySelector({json.dumps(selector)});
                e.scrollIntoView({{block: "center", behavior: "instant"}});
                const r = e.getBoundingClientRect(), at = [r.x + r.width / 2, r.y + r.height / 2];
                const top = document.elementFromPoint(...at), now = at.join();
                if ((now === was && top && (e.contains(top) || top.contains(e))) || i > 40) return at;
                was = now; await new Promise(done => setTimeout(done, 50));
            }} }})()"""
        x, y = await self.js(found)
        for kind in ("mousePressed", "mouseReleased"):
            await self.command("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left",
                               clickCount=1)

    async def type(self, selector: str, text: str) -> None:
        await self.js(f"document.querySelector({json.dumps(selector)}).focus()")
        await self.command("Input.insertText", text=text)


class Browser:
    def __init__(self, program: str, profile: Path, microphone: Path) -> None:
        self.program, self.profile, self.microphone = program, profile, microphone
        self.tabs: list[Tab] = []

    async def __aenter__(self) -> "Browser":
        self.process = subprocess.Popen(
            [self.program, "--headless=new", "--remote-debugging-port=0",
             f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--disable-sync", "--disable-background-networking",
             "--disable-component-update", "--disable-default-apps", "--mute-audio",
             # On macOS that sandbox keeps Chrome from reading the microphone's WAV file.
             "--disable-features=AudioServiceSandbox",
             "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
             f"--use-file-for-fake-audio-capture={self.microphone}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ready = self.profile / "DevToolsActivePort"
        async with asyncio.timeout(30):
            while not ready.exists() or len(ready.read_text().splitlines()) < 2:
                await asyncio.sleep(0.1)
        self.port = int(ready.read_text().splitlines()[0])
        return self

    async def __aexit__(self, *_: object) -> None:
        for tab in self.tabs:
            tab.reading.cancel()
            await tab.socket.close()
        try:  # ask it to close, as a person would: its helper processes go with it
            async with self._control() as control:
                await control.socket.send('{"id": 1, "method": "Browser.close"}')
                await asyncio.to_thread(self.process.wait, 15)
        except (OSError, ConnectionClosed, subprocess.TimeoutExpired):
            self.process.kill()  # only the process this test started
            await asyncio.to_thread(self.process.wait, 15)

    @asynccontextmanager
    async def _control(self) -> AsyncIterator[Tab]:
        def ask() -> Any:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version",
                                        timeout=10) as answer:
                return json.load(answer)

        version = await asyncio.to_thread(ask)
        async with connect(version["webSocketDebuggerUrl"], max_size=None) as socket:
            control = Tab(socket)
            try:
                yield control
            finally:
                control.reading.cancel()

    async def tab(self) -> Tab:
        """A new page with its own cookies and storage, as on another device."""
        async with self._control() as control:
            context = await control.command("Target.createBrowserContext")
            target = await control.command("Target.createTarget", url="about:blank",
                                           browserContextId=context["browserContextId"])
        tab = Tab(await connect(f"ws://127.0.0.1:{self.port}/devtools/page/{target['targetId']}",
                                max_size=None))
        for domain in ("Runtime", "Page", "Log"):
            await tab.command(f"{domain}.enable")
        self.tabs.append(tab)
        return tab
