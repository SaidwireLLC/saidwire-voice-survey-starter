"""The same survey, but each answer comes from a WAV file instead of the microphone.

    pip install websockets
    export SAIDWIRE_API_KEY=...     # free key at https://saidwire.com/dev
    python examples/survey_from_wav.py answer1.wav answer2.wav answer3.wav

Give one WAV per question in questions.json, in order. Each must be 16-bit mono (8 to 48 kHz).
To convert an audio file:  ffmpeg -i answer.m4a -ac 1 -ar 16000 answer1.wav
Good for trying the survey with no microphone, for tests, and for audio files you already have.
"""
import asyncio, json, os, sys, wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from survey import listen, save, start  # noqa: E402  (the streaming code lives in survey.py)


async def wav_frames(pcm, rate):
    """Yield the audio in 20 ms pieces at normal speed, the way a live call would arrive."""
    step = rate // 50 * 2                                    # 20 ms of 16-bit samples
    for i in range(0, len(pcm), step):
        yield pcm[i:i + step]
        await asyncio.sleep(0.02)


async def main(paths):
    with open("questions.json") as f:
        questions = json.load(f)
    if len(paths) != len(questions):
        sys.exit(f"questions.json has {len(questions)} questions, so give {len(questions)} WAV files.")
    rows = []
    for q, path in zip(questions, paths):
        with wave.open(path) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                sys.exit(f"{path}: need a 16-bit mono WAV")
            rate, pcm = w.getframerate(), w.readframes(w.getnframes())
        print(f"\n{q['text']}   ({path})")
        rows.append({"id": q["id"], "question": q["text"], "answer": await listen(wav_frames(pcm, rate), rate)})
        save(rows)
    print(f"\nSaved {len(rows)} answers to answers.json and answers.csv")


if __name__ == "__main__":
    start(main, sys.argv[1:])
