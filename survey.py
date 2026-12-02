"""Voice survey: show each question, listen on the microphone, save what was said.

    pip install -r requirements.txt
    export SAIDWIRE_API_KEY=...     # free key at https://saidwire.com/dev
    python survey.py                # add --speak to hear each question read aloud
"""
import asyncio, csv, json, os, shutil, subprocess, sys

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

RATE, MAX_SECONDS = 16000, 45       # 16 kHz, 16-bit mono audio; the longest answer we wait for
URL = os.environ.get("SAIDWIRE_URL", "wss://api.saidwire.com/v1/listen")
CLOSE = json.dumps({"type": "CloseStream"})


def speak(text):
    """Optional: read the question aloud with a voice built into the computer, if it has one."""
    tool = shutil.which("say") or shutil.which("espeak")
    if tool:
        subprocess.run([tool, text], check=False)


async def mic_frames():
    """Yield 50 ms pieces of microphone audio until MAX_SECONDS have passed."""
    import sounddevice as sd
    loop, queue = asyncio.get_running_loop(), asyncio.Queue()
    def on_audio(data, *_):
        loop.call_soon_threadsafe(queue.put_nowait, bytes(data))
    with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=RATE // 20, callback=on_audio):
        for _ in range(MAX_SECONDS * 20):
            yield await queue.get()


async def listen(frames, rate=RATE):
    """Stream audio to Wire-1 and return the final transcript once the speaker pauses."""
    query = f"?encoding=linear16&sample_rate={rate}&interim_results=true&punctuate=true&endpointing=800"
    headers = {"Authorization": f"Token {os.environ['SAIDWIRE_API_KEY']}"}
    finals = []
    async with connect(URL + query, additional_headers=headers) as ws:
        async def send():
            async for frame in frames:
                await ws.send(frame)
            await ws.send(CLOSE)                              # no more audio: ask for the last words
        sender = asyncio.create_task(send())
        async for raw in ws:                                  # ends when the server closes the stream
            m = json.loads(raw)
            if m["type"] == "Error":
                sys.exit(f"\nSaidwire error: {m.get('err_msg')}")
            if m["type"] != "Results":
                continue
            text = m["channel"]["alternatives"][0]["transcript"]
            print(f"\r  > {' '.join(finals + [text])}", end="", flush=True)   # live words as they arrive
            if m["is_final"] and text:
                finals.append(text)                           # final words never change
            if m["speech_final"] and finals and not sender.done():
                sender.cancel()                               # they paused: stop the microphone
                await ws.send(CLOSE)
    print()
    return " ".join(finals)


def save(rows):
    with open("answers.json", "w") as f:
        json.dump(rows, f, indent=2)
    with open("answers.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=["id", "question", "answer"])
        out.writeheader()
        out.writerows(rows)


async def main():
    with open("questions.json") as f:
        questions = json.load(f)
    rows = []
    for q in questions:
        print(f"\n{q['text']}")
        if "--speak" in sys.argv:
            speak(q["text"])
        rows.append({"id": q["id"], "question": q["text"], "answer": await listen(mic_frames())})
        save(rows)                                            # saved after every answer
    print(f"\nSaved {len(rows)} answers to answers.json and answers.csv")


def start(survey, *args):
    if not os.environ.get("SAIDWIRE_API_KEY"):
        sys.exit("Set SAIDWIRE_API_KEY to run this. Free key, no card: https://saidwire.com/dev")
    try:
        asyncio.run(survey(*args))
    except InvalidStatus as e:                                # 401 wrong key, 402 free hours used up, 429 too many streams
        sys.exit(f"Saidwire refused the connection: HTTP {e.response.status_code}. For 401, check SAIDWIRE_API_KEY.")


if __name__ == "__main__":
    start(main)
