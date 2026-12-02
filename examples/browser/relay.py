"""Voice survey in a web page. The page talks to this small relay, and the relay talks to Saidwire,
so the API key stays on your computer or server and never sits in the page.

    pip install websockets
    export SAIDWIRE_API_KEY=...     # free key at https://saidwire.com/dev
    python examples/browser/relay.py
    # then open http://localhost:8080 and allow the microphone

Saidwire has no short-lived browser tokens, so a page must not connect to the API directly.
Before you put this on the internet: serve it over https, set ALLOWED_ORIGIN to your site, and add
your own login check, because anyone who can reach the relay can spend your audio hours.
"""
import asyncio, contextlib, json, os, pathlib, urllib.parse

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

PORT = int(os.environ.get("PORT", "8080"))
URL = os.environ.get("SAIDWIRE_URL", "wss://api.saidwire.com/v1/listen")
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", f"http://localhost:{PORT}")
PAGE = (pathlib.Path(__file__).parent / "index.html").read_bytes()
CLOSE = json.dumps({"type": "CloseStream"})


def page_or_socket(connection, request):
    """Serve the page on a normal request; let /live through as a WebSocket only from our own page."""
    if request.path.startswith("/live"):
        if request.headers.get("Origin") != ALLOWED_ORIGIN:
            return connection.respond(403, "Wrong origin\n")
        return None
    headers = Headers({"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(PAGE))})
    return Response(200, "OK", headers, PAGE)


async def relay(browser):
    """One survey answer: audio goes up, transcript messages come back down unchanged."""
    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(browser.request.path).query).get("sample_rate", [""])[0]
    rate = asked if asked.isdigit() else "16000"
    query = urllib.parse.urlencode({"encoding": "linear16", "sample_rate": rate, "interim_results": "true",
                                    "punctuate": "true", "endpointing": "800"})
    headers = {"Authorization": f"Token {os.environ['SAIDWIRE_API_KEY']}"}
    try:
        async with connect(f"{URL}?{query}", additional_headers=headers) as saidwire:
            async def up():
                try:
                    async for message in browser:
                        if not isinstance(message, bytes):
                            break                                 # any text from the page means "done"
                        await saidwire.send(message)              # microphone audio
                except ConnectionClosed:
                    pass
                with contextlib.suppress(ConnectionClosed):
                    await saidwire.send(CLOSE)                    # ask for the last words, then the stream ends
            sender = asyncio.create_task(up())
            try:
                async for message in saidwire:                    # Results and Metadata, as JSON text
                    await browser.send(message)
            finally:
                sender.cancel()
    except ConnectionClosed:
        pass                                                      # the page went away, or the stream ended
    except Exception as error:                                    # for example a wrong key (HTTP 401)
        print("relay:", error, flush=True)
        with contextlib.suppress(ConnectionClosed):
            await browser.send(json.dumps({"type": "Error", "err_msg": "The relay could not reach Saidwire. Check the key on the server."}))


async def main():
    if not os.environ.get("SAIDWIRE_API_KEY"):
        raise SystemExit("Set SAIDWIRE_API_KEY to run this. Free key, no card: https://saidwire.com/dev")
    async with serve(relay, "localhost", PORT, process_request=page_or_socket):
        print(f"Open http://localhost:{PORT}", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
