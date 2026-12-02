"""Local tests for the starter. No key, no network beyond 127.0.0.1, no real microphone, no speech model.

    pip install websockets ruff
    python tests/run_tests.py

1. The mock server follows the documented /v1/listen protocol (checked with a bare client).
2. examples/survey_from_wav.py runs end to end against the mock and writes the right answers.
3. survey.py runs end to end with a stand-in microphone (tests/fake_mic) against the mock.
4. A wrong or missing key stops the scripts with a plain message.
5. examples/browser/relay.py serves the page, refuses other origins and relays one answer.
6. Every Python file compiles and passes ruff; the page's script passes `node --check` when node is installed.
"""
import asyncio, csv, json, os, pathlib, shutil, socket, subprocess, sys, tempfile, urllib.request

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from make_wavs import tone_wav  # noqa: E402
from mock_wire1 import SCRIPT, TEST_KEY, MockWire1  # noqa: E402

PY, AUDIO, OUT = sys.executable, ROOT / "tests" / "audio", ROOT / "tests" / "out"
passed = failed = 0
EXPECT = [" ".join(words) for words in SCRIPT]


def ok(cond, name):
    global passed, failed
    passed, failed = passed + bool(cond), failed + (not cond)
    print(("  ok    " if cond else "  FAIL  ") + name)


def pcm_of(name):
    import wave
    with wave.open(str(AUDIO / name)) as w:
        return w.getframerate(), w.readframes(w.getnframes())


async def stream(url, name, key=TEST_KEY, query="", after=None, pace=0.004):
    """Bare client: send a clip, run `after(ws)`, then read to the end. Returns (messages, close code)."""
    rate, pcm = pcm_of(name)
    got = []
    async with connect(f"{url}?encoding=linear16&sample_rate={rate}{query}", additional_headers={"Authorization": f"Token {key}"}) as ws:
        async def read():
            try:
                async for raw in ws:
                    got.append(json.loads(raw))
            except ConnectionClosed:
                pass
        reader = asyncio.create_task(read())
        step = rate // 50 * 2
        for i in range(0, len(pcm), step):
            await ws.send(pcm[i:i + step])
            await asyncio.sleep(pace)
        if after:
            await after(ws)
        await asyncio.wait_for(reader, 8)
        return got, ws.close_code


def results(msgs, final=None):
    return [m for m in msgs if m["type"] == "Results" and (final is None or m["is_final"] == final)]


def text(m):
    return m["channel"]["alternatives"][0]["transcript"]


async def test_protocol():
    print("1. mock server protocol")
    mock = await MockWire1().start()
    close = lambda ws: ws.send(json.dumps({"type": "CloseStream"}))  # noqa: E731
    try:
        try:
            await stream(mock.url, "answer1.wav", key="sk_wrong")
            ok(False, "wrong key is refused")
        except InvalidStatus as e:
            body = json.loads(e.response.body)
            ok(e.response.status_code == 401 and body["err_code"] == "INVALID_AUTH" and "x-request-id" in e.response.headers, "wrong key: HTTP 401, err_code, x-request-id")
        try:
            await stream(mock.url, "answer1.wav", query="&language=fr")
            ok(False, "non-English is refused")
        except InvalidStatus as e:
            ok(e.response.status_code == 400, "language=fr: HTTP 400 (English only)")
        mock.streams.clear()

        got, code = await stream(mock.url, "answer1.wav", query="&interim_results=true&punctuate=true&endpointing=800", after=close)
        fin, inter = results(got, True), results(got, False)
        ok(len(inter) == 4 and [text(m) for m in inter][-1] == EXPECT[0], "interim results grow word by word (4)")
        ok(len(fin) == 1 and text(fin[0]) == EXPECT[0] and fin[0]["speech_final"] is True, "a pause gives one final with speech_final=true")
        ok(got[-1]["type"] == "Metadata" and code == 1000, "CloseStream: Metadata last, close code 1000")
        ok(got.index(fin[0]) < len(got) - 1 and all(not m["speech_final"] for m in inter), "interims never carry speech_final")

        got, _ = await stream(mock.url, "answer2.wav", query="&endpointing=800", after=close)
        ok(not results(got, False) and text(results(got, True)[0]) == EXPECT[1], "no interim_results: finals only; 8 kHz audio read at sample_rate=8000")

        got, code = await stream(mock.url, "answer3.wav", query="&interim_results=true", after=close)
        fin = results(got, True)
        ok(len(fin) == 1 and text(fin[0]) == EXPECT[2] and fin[0]["speech_final"] is False and code == 1000, "no pause in the audio: CloseStream flushes the last final")

        async def finalize_then_close(ws):
            await ws.send(json.dumps({"type": "Finalize"}))
            await asyncio.sleep(0.2)
            await close(ws)
        got, _ = await stream(mock.url, "answer3.wav", after=finalize_then_close)
        fin = results(got, True)
        ok(fin and fin[0]["from_finalize"] is True and text(fin[0]) == " ".join(SCRIPT[0][:3]), "Finalize returns a final at once (from_finalize)")

        async def nonsense_then_close(ws):
            await ws.send(json.dumps({"type": "Nonsense"}))
            await asyncio.sleep(0.2)
            await close(ws)
        got, code = await stream(mock.url, "answer3.wav", after=nonsense_then_close)
        errs = [m for m in got if m["type"] == "Error"]
        ok(len(errs) == 1 and errs[0]["err_code"] == "BAD_MESSAGE" and got[-1]["type"] == "Metadata" and code == 1000, "an unknown message gets an Error with err_code and err_msg")
    finally:
        await mock.stop()

    quick = await MockWire1(idle_timeout_s=0.6).start()
    try:
        async def keepalive_then_close(ws):
            for _ in range(6):
                await asyncio.sleep(0.25)
                await ws.send(json.dumps({"type": "KeepAlive"}))
            await ws.send(json.dumps({"type": "CloseStream"}))
        got, code = await stream(quick.url, "answer3.wav", after=keepalive_then_close)
        ok(code == 1000 and not [m for m in got if m["type"] == "Error"], "KeepAlive holds a quiet stream open")
        got, code = await stream(quick.url, "answer3.wav", after=lambda ws: asyncio.sleep(1.2))
        ok(got[-1]["type"] == "Error" and got[-1]["err_code"] == "IDLE_TIMEOUT" and code == 1008, "no audio and no KeepAlive: Error, then closed")
    finally:
        await quick.stop()


def workdir(name):
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    shutil.copy(ROOT / "questions.json", d)
    return d


async def run(args, cwd, env, timeout=60):
    full = {k: v for k, v in os.environ.items() if k not in ("SAIDWIRE_API_KEY", "SAIDWIRE_URL")}
    full.update(env, PYTHONDONTWRITEBYTECODE="1")
    p = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out, _ = await asyncio.wait_for(p.communicate(), timeout)
    return p.returncode, out.decode()


def check_answers(d, label):
    questions = json.loads((ROOT / "questions.json").read_text())
    try:
        rows = json.loads((d / "answers.json").read_text())
        with open(d / "answers.csv", newline="") as f:
            table = list(csv.DictReader(f))
    except (OSError, ValueError):
        ok(False, f"{label}: answers.json and answers.csv written")
        return
    ok([r["answer"] for r in rows] == EXPECT, f"{label}: answers.json has the 3 expected answers")
    ok([r["id"] for r in rows] == [q["id"] for q in questions] and [r["question"] for r in rows] == [q["text"] for q in questions], f"{label}: ids and question text kept in order")
    ok(table == rows, f"{label}: answers.csv has the same rows")


async def test_scripts():
    mock = await MockWire1().start()
    env = {"SAIDWIRE_API_KEY": TEST_KEY, "SAIDWIRE_URL": mock.url}
    try:
        print("2. examples/survey_from_wav.py end to end against the mock")
        d = workdir("from_wav")
        code, out = await run([PY, str(ROOT / "examples" / "survey_from_wav.py")] + [str(AUDIO / f"answer{n}.wav") for n in (1, 2, 3)], d, env)
        ok(code == 0 and "Saved 3 answers" in out, "exit 0 and 'Saved 3 answers'")
        check_answers(d, "from_wav")
        ok(len(mock.streams) == 3 and all(s["close_code"] == 1000 and s["texts"].count("CloseStream") == 1 for s in mock.streams), "3 streams, each closed once with CloseStream (code 1000)")
        ok([s["query"]["sample_rate"] for s in mock.streams] == ["16000", "8000", "16000"] and all(s["query"]["encoding"] == "linear16" for s in mock.streams), "sample_rate follows each WAV; encoding=linear16")
        ok(TEST_KEY not in out, "the key is never printed")
        mock.streams.clear()

        print("3. survey.py end to end with a stand-in microphone")
        d = workdir("mic")
        wavs = os.pathsep.join(str(AUDIO / n) for n in ("answer1.wav", "answer2_16k.wav", "answer3.wav"))
        code, out = await run([PY, str(ROOT / "survey.py")], d, dict(env, FAKE_MIC_WAVS=wavs, PYTHONPATH=str(ROOT / "tests" / "fake_mic")))
        ok(code == 0 and "Saved 3 answers" in out, "exit 0 and 'Saved 3 answers'")
        check_answers(d, "mic")
        ok(len(mock.streams) == 3 and all(s["close_code"] == 1000 for s in mock.streams), "3 streams, each ended after the speaker paused")
        ok(all(q in out for q in ("How was your visit today?", "Would you recommend us")), "questions are shown")
        mock.streams.clear()

        print("4. wrong or missing key")
        d = workdir("badkey")
        for script, extra in ((ROOT / "examples" / "survey_from_wav.py", [str(AUDIO / f"answer{n}.wav") for n in (1, 2, 3)]), (ROOT / "survey.py", [])):
            code, out = await run([PY, str(script)] + extra, d, dict(env, SAIDWIRE_API_KEY="sk_wrong", FAKE_MIC_WAVS=wavs, PYTHONPATH=str(ROOT / "tests" / "fake_mic")))
            ok(code != 0 and "401" in out and "Traceback" not in out and not (d / "answers.json").exists(), f"{script.name}: wrong key stops with a plain 401 message, nothing saved")
            code, out = await run([PY, str(script)] + extra, d, {"SAIDWIRE_URL": mock.url})
            ok(code != 0 and "saidwire.com/dev" in out and "Traceback" not in out, f"{script.name}: missing key says where to get one")
        ok(not mock.streams, "no stream was opened without a good key")

        print("5. examples/browser/relay.py")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        full = {k: v for k, v in os.environ.items()}
        full.update(env, PORT=str(port), PYTHONDONTWRITEBYTECODE="1")
        relay = await asyncio.create_subprocess_exec(PY, str(ROOT / "examples" / "browser" / "relay.py"), env=full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            await asyncio.wait_for(relay.stdout.readline(), 10)
            page = await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://localhost:{port}/", timeout=5).read().decode())
            ok("<title>Voice survey</title>" in page and "/live?sample_rate=" in page, "GET / serves the survey page")
            ok(TEST_KEY not in page and "Authorization" not in page and "sk_" not in page, "the page holds no key and no auth header")
            try:
                async with connect(f"ws://localhost:{port}/live?sample_rate=16000", origin="http://evil.example"):
                    ok(False, "another origin is refused")
            except InvalidStatus as e:
                ok(e.response.status_code == 403, "another origin is refused (403)")
            rate, pcm = pcm_of("answer3.wav")
            got = []
            async with connect(f"ws://localhost:{port}/live?sample_rate={rate}", origin=f"http://localhost:{port}") as ws:
                for i in range(0, len(pcm), 1600):
                    await ws.send(pcm[i:i + 1600])
                    await asyncio.sleep(0.01)
                await ws.send("stop")
                try:
                    async for raw in ws:
                        got.append(json.loads(raw))
                except ConnectionClosed:
                    pass
            fin = results(got, True)
            ok(fin and text(fin[-1]) == " ".join(SCRIPT[0][:3]) and got[-1]["type"] == "Metadata", "page -> relay -> mock: final transcript and Metadata come back")
            up = mock.streams[-1]
            ok(up["texts"] == ["CloseStream"] and up["audio_bytes"] == len(pcm) and up["query"]["interim_results"] == "true", "relay sent all the audio, then CloseStream")
        finally:
            relay.terminate()
            await relay.wait()
    finally:
        await mock.stop()


def test_lint():
    print("6. syntax and lint")
    files = sorted(p for p in ROOT.rglob("*.py") if ".venv" not in p.parts and "out" not in p.parts)
    bad = []
    for p in files:
        try:
            compile(p.read_text(), str(p), "exec")
        except SyntaxError as e:
            bad.append(f"{p.name}: {e}")
    ok(not bad, f"{len(files)} Python files compile" + (": " + "; ".join(bad) if bad else ""))
    r = subprocess.run([PY, "-m", "ruff", "check", "--no-cache", str(ROOT)], capture_output=True, text=True)
    ok(r.returncode == 0, "ruff check: " + (r.stdout.strip().splitlines() or ["no output"])[-1])
    html = (ROOT / "examples" / "browser" / "index.html").read_text()
    script = html[html.index("<script>") + 8:html.index("</script>")]
    if shutil.which("node"):
        with tempfile.TemporaryDirectory() as t:
            js = pathlib.Path(t) / "page.js"
            js.write_text(script)
            r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
        ok(r.returncode == 0, "node --check on the page script" + ("" if r.returncode == 0 else ": " + r.stderr[-200:]))
    else:
        print("  skip  node is not installed, so the page script was not syntax-checked")
    for name in ("questions.json",):
        ok(isinstance(json.loads((ROOT / name).read_text()), list), f"{name} is valid JSON")


async def main():
    AUDIO.mkdir(exist_ok=True)
    tone_wav(str(AUDIO / "answer1.wav"), 4)
    tone_wav(str(AUDIO / "answer2.wav"), 5, rate=8000)
    tone_wav(str(AUDIO / "answer3.wav"), 3, tail_s=0.1)
    tone_wav(str(AUDIO / "answer2_16k.wav"), 5)
    await test_protocol()
    await test_scripts()
    test_lint()
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
