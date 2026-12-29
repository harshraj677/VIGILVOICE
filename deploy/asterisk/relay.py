"""Passes the sound of 700 between Asterisk and vigilvoice.sip_bridge, in whole messages.

Asterisk 22 ends the call if the rest of an AudioSocket message comes more than 5 ms after its
beginning, and on the way into the container a message can be cut like that. So Asterisk
connects to this relay beside it, which waits for the rest and hands over complete messages.
"""

import asyncio
import sys

PORT = 9092


async def whole(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while True:
        head = await reader.readexactly(3)  # the kind, then the length
        writer.write(head + await reader.readexactly(int.from_bytes(head[1:], "big")))
        await writer.drain()


async def call(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    lines = [writer]
    try:
        there, back = await asyncio.wait_for(asyncio.open_connection(*BRIDGE), 5)
        lines.append(back)
        ways = [asyncio.create_task(whole(reader, back)), asyncio.create_task(whole(there, writer))]
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)
    except OSError as e:  # also the time limit. Asterisk then ends the call
        print(f"relay: the bridge does not answer: {e or type(e).__name__}", flush=True)
    finally:
        for line in lines:
            line.close()


async def main() -> None:
    server = await asyncio.start_server(call, "127.0.0.1", PORT)
    await server.serve_forever()


if __name__ == "__main__":
    host, _, port = sys.argv[1].rpartition(":")
    BRIDGE = (host, int(port))
    asyncio.run(main())
