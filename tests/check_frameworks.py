"""Extra check for the two framework examples. Run it with a Python that has the frameworks installed:

    pip install pipecat-saidwire livekit-agents livekit-plugins-saidwire websockets
    python tests/check_frameworks.py

1. examples/pipecat_survey.py runs end to end against the local mock server (no key, no network).
2. examples/livekit_survey_agent.py imports, saidwire.STT() builds, and the event it listens for exists.
   The LiveKit agent itself is NOT run: that needs a LiveKit account, a voice and a voice activity model.
"""
import asyncio, importlib.metadata as md, json, os, pathlib, shutil, subprocess, sys, types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from make_wavs import tone_wav  # noqa: E402
from mock_wire1 import SCRIPT, TEST_KEY, MockWire1  # noqa: E402

AUDIO, OUT = ROOT / "tests" / "audio", ROOT / "tests" / "out" / "pipecat"
passed = failed = 0


def ok(cond, name):
    global passed, failed
    passed, failed = passed + bool(cond), failed + (not cond)
    print(("  ok    " if cond else "  FAIL  ") + name)


async def pipecat_check():
    print(f"1. pipecat_survey.py (pipecat-ai {md.version('pipecat-ai')})")
    AUDIO.mkdir(exist_ok=True)
    for name, words, tail in (("p1.wav", 4, 1.2), ("p2.wav", 5, 1.2), ("p3.wav", 3, 0.1)):
        tone_wav(str(AUDIO / name), words, tail_s=tail)
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    shutil.copy(ROOT / "questions.json", OUT)
    mock = await MockWire1().start()
    env = dict(os.environ, SAIDWIRE_API_KEY=TEST_KEY, SAIDWIRE_URL=mock.url, PYTHONDONTWRITEBYTECODE="1")
    try:
        p = await asyncio.create_subprocess_exec(sys.executable, str(ROOT / "examples" / "pipecat_survey.py"), *[str(AUDIO / f"p{n}.wav") for n in (1, 2, 3)],
                                                 cwd=OUT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), 120)
    finally:
        await mock.stop()
    ok(p.returncode == 0 and b"Saved 3 answers" in out, "exit 0 and 'Saved 3 answers'")
    words = (SCRIPT[0] * 3)[:12]                                 # one stream for the whole survey: 4 + 5 + 3 words
    want = [" ".join(words[:4]), " ".join(words[4:9]), " ".join(words[9:])]
    try:
        got = [r["answer"] for r in json.loads((OUT / "answers.json").read_text())]
    except (OSError, ValueError):
        got = None
    ok(got == want, f"answers match what the mock said: {got}")
    ok(len(mock.streams) == 1 and mock.streams[0]["texts"].count("Finalize") == 3, "one stream; the plugin sent Finalize after each answer")
    ok(mock.streams[0]["texts"][-1] == "CloseStream" and mock.streams[0]["query"].get("encoding") == "linear16", "stream ended with CloseStream; audio sent as linear16")
    if p.returncode != 0:
        print(out.decode()[-1500:])


def livekit_check():
    print(f"2. livekit_survey_agent.py (livekit-agents {md.version('livekit-agents')})")
    try:
        import livekit.plugins.silero  # noqa: F401
        real_vad = True
    except ImportError:                                           # the voice activity model is not installed here: stand in for the import only
        import livekit.plugins
        stub = types.ModuleType("livekit.plugins.silero")
        stub.VAD = type("VAD", (), {"load": staticmethod(lambda: None)})
        sys.modules["livekit.plugins.silero"] = livekit.plugins.silero = stub
        real_vad = False
    os.chdir(ROOT)
    import importlib.util
    spec = importlib.util.spec_from_file_location("livekit_survey_agent", ROOT / "examples" / "livekit_survey_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ok(len(mod.QUESTIONS) == 3 and callable(mod.entrypoint), "the example imports and reads questions.json" + ("" if real_vad else " (voice activity import stubbed)"))
    from livekit.agents import UserInputTranscribedEvent
    from livekit.agents.voice.events import EventTypes
    from livekit.plugins import saidwire
    ok("user_input_transcribed" in EventTypes.__args__ and {"transcript", "is_final"} <= set(UserInputTranscribedEvent.model_fields), "session event user_input_transcribed has transcript and is_final")
    stt = saidwire.STT(api_key=TEST_KEY)
    ok(type(stt).__name__ == "STT", f"saidwire.STT() builds (livekit-plugins-saidwire {saidwire.__version__})")
    agent = mod.Surveyor()
    ok("How was your visit today?" in agent.instructions, "the agent's instructions carry the survey questions")


if __name__ == "__main__":
    asyncio.run(pipecat_check())
    livekit_check()
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
