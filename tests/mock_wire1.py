"""A small local stand-in for the Saidwire streaming endpoint, for tests. No key, no network, no speech model.

It follows the documented /v1/listen WebSocket protocol (https://saidwire.com/docs/api):
  connect     ws://127.0.0.1:<port>/v1/listen?encoding=linear16&sample_rate=...&interim_results=...&punctuate=...&endpointing=...
              header "Authorization: Token <key>" (or Bearer); a wrong key gets HTTP 401
  client ->   binary 16-bit PCM frames; {"type": "KeepAlive"}; {"type": "Finalize"}; {"type": "CloseStream"}
  server ->   Results (is_final, speech_final, channel.alternatives[0].transcript), Metadata (once, at the end), Error
  a stream with no audio and no KeepAlive for 10 seconds gets an Error and is closed

The "recognizer" is an energy detector: every tone burst in the audio counts as one word. Stream number N gets its words
from SCRIPT[N], so each survey question gets a different, predictable answer.
"""
import array
import asyncio
import http
import json
import math
import sys
import time
import urllib.parse
import uuid

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

TEST_KEY = "sk_test_mock.not_a_real_key"
SCRIPT = [
    ["The", "food", "was", "great."],
    ["Service", "was", "a", "little", "slow."],
    ["Yes", "I", "would."],
]
FRAME_S, GAP_END_S, THRESHOLD_DB = 0.01, 0.06, -30.0


class Recognizer:
    """Turns PCM into words (one per tone burst) and finds pauses, on audio time."""

    def __init__(self, rate, words):
        self.frame, self.words, self.buf = max(1, int(rate * FRAME_S)), words, array.array("h")
        self.t, self.burst, self.last_loud, self.n, self.open, self.last_word_end = 0.0, None, 0.0, 0, [], None

    def feed(self, pcm):
        """Returns a list of ("word", text) and ("pause", seconds since the last word) events."""
        self.buf.frombytes(pcm[: len(pcm) // 2 * 2])
        if sys.byteorder == "big":
            self.buf.byteswap()
        events = []
        while len(self.buf) >= self.frame:
            fr, self.buf = self.buf[: self.frame], self.buf[self.frame:]
            power = sum(s * s for s in fr) / len(fr) / (32768.0 ** 2)
            self.t += FRAME_S
            if 10 * math.log10(power + 1e-12) > THRESHOLD_DB:
                self.burst = self.burst if self.burst is not None else self.t
                self.last_loud = self.t
            elif self.burst is not None and self.t - self.last_loud >= GAP_END_S:
                events.append(("word", self._commit()))
            if self.burst is None and self.open:
                events.append(("pause", self.t - self.last_word_end))
        return events

    def _commit(self):
        word = self.words[self.n % len(self.words)]
        self.n, self.burst, self.last_word_end = self.n + 1, None, self.last_loud
        self.open.append(word)
        return word

    def cut(self):
        """Close the open utterance (including a word still being spoken) and return its words."""
        if self.burst is not None:
            self._commit()
        words, self.open = self.open, []
        return words


class MockWire1:
    def __init__(self, key=TEST_KEY, idle_timeout_s=10.0):
        self.key, self.idle_timeout_s, self.streams, self.server, self.port = key, idle_timeout_s, [], None, 0

    async def start(self, port=0):
        self.server = await serve(self._handle, "127.0.0.1", port, process_request=self._check)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    @property
    def url(self):
        return f"ws://127.0.0.1:{self.port}/v1/listen"

    def _check(self, connection, request):
        """Refuse a bad path, key, language or encoding before the WebSocket opens, the way the API does."""
        rid = str(uuid.uuid4())
        url = urllib.parse.urlsplit(request.path)
        q = dict(urllib.parse.parse_qsl(url.query))

        def refuse(status, code, msg):
            r = connection.respond(status, json.dumps({"err_code": code, "err_msg": msg, "request_id": rid}))
            r.headers["x-request-id"] = rid
            return r

        if url.path != "/v1/listen":
            return refuse(http.HTTPStatus.NOT_FOUND, "NOT_FOUND", "No such path.")
        auth = request.headers.get("Authorization", "")
        key = auth.split(" ", 1)[1].strip() if auth.lower().startswith(("token ", "bearer ")) else ""
        if key != self.key:
            return refuse(http.HTTPStatus.UNAUTHORIZED, "INVALID_AUTH", "Invalid credentials.")
        if not q.get("language", "en").lower().startswith("en"):
            return refuse(http.HTTPStatus.BAD_REQUEST, "UNSUPPORTED_LANGUAGE", "English only.")
        if q.get("encoding", "linear16") != "linear16":
            return refuse(http.HTTPStatus.BAD_REQUEST, "UNSUPPORTED_AUDIO", "This mock reads linear16 only.")
        connection.sw = {"rid": rid, "q": q}
        return None

    async def _handle(self, ws):
        rid, q = ws.sw["rid"], ws.sw["q"]
        rate = int(q.get("sample_rate", "16000"))
        ep = q.get("endpointing", "800")
        endpoint_s = None if ep.lower() == "false" else max(500, int(float(ep))) / 1000.0
        interim = q.get("interim_results", "").lower() in ("1", "true", "yes")
        log = {"query": q, "request_id": rid, "audio_bytes": 0, "texts": [], "sent": [], "close_code": None}
        self.streams.append(log)
        rec = Recognizer(rate, SCRIPT[(len(self.streams) - 1) % len(SCRIPT)])
        last_rx = time.monotonic()

        async def send(m):
            log["sent"].append(m)
            await ws.send(json.dumps(m))

        async def results(words, is_final, speech_final=False, from_finalize=False):
            await send({"type": "Results", "channel_index": [0, 1], "is_final": is_final, "speech_final": speech_final,
                        "from_finalize": from_finalize,
                        "channel": {"alternatives": [{"transcript": " ".join(words), "confidence": 0.95}]},
                        "metadata": {"request_id": rid}})

        async def close_stream():
            words = rec.cut()
            if words:
                await results(words, True)
            await send({"type": "Metadata", "request_id": rid, "duration": round(log["audio_bytes"] / 2 / rate, 3), "channels": 1})
            log["close_code"] = 1000
            await ws.close(1000)

        async def idle_watch():
            while True:
                await asyncio.sleep(0.05)
                if time.monotonic() - last_rx > self.idle_timeout_s:
                    await send({"type": "Error", "err_code": "IDLE_TIMEOUT", "request_id": rid,
                                "err_msg": "No audio or KeepAlive received within the timeout window."})
                    log["close_code"] = 1008
                    await ws.close(1008)
                    return

        watcher = asyncio.create_task(idle_watch())
        try:
            async for msg in ws:
                last_rx = time.monotonic()
                if isinstance(msg, bytes):
                    if not msg:
                        await close_stream()
                        break
                    log["audio_bytes"] += len(msg)
                    for kind, val in rec.feed(msg):
                        if kind == "word" and interim:
                            await results(list(rec.open), False)
                        elif kind == "pause" and rec.open and val >= (endpoint_s or 1.0):
                            await results(rec.cut(), True, speech_final=endpoint_s is not None)
                    continue
                try:
                    typ = json.loads(msg).get("type")
                except ValueError:
                    typ = "?"
                log["texts"].append(typ)
                if typ == "Finalize":
                    await results(rec.cut(), True, from_finalize=True)
                elif typ == "CloseStream":
                    await close_stream()
                    break
                elif typ != "KeepAlive":
                    await send({"type": "Error", "err_code": "BAD_MESSAGE", "err_msg": f"unknown {typ}", "request_id": rid})
        except ConnectionClosed:
            pass
        finally:
            watcher.cancel()


async def _main(port):
    mock = await MockWire1().start(port)
    print(f"mock Wire-1 on {mock.url}   test key: {TEST_KEY}", flush=True)
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(_main(int(sys.argv[1]) if len(sys.argv) > 1 else 18765))
