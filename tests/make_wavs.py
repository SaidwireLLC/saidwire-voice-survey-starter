"""Make small test clips for the mock server: each "word" is a short tone, so no speech and no model are needed.

    python tests/make_wavs.py tests/audio
"""
import math, os, struct, sys, wave


def tone_wav(path, words, rate=16000, tail_s=1.2):
    """`words` tone bursts (0.18 s each, 0.12 s apart), then `tail_s` of silence."""
    samples = [0] * int(rate * 0.3)
    for _ in range(words):
        samples += [int(12000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(int(rate * 0.18))]
        samples += [0] * int(rate * 0.12)
    samples += [0] * int(rate * tail_s)
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "tests/audio"
    os.makedirs(out, exist_ok=True)
    tone_wav(os.path.join(out, "answer1.wav"), 4)                        # pause at the end: the server ends the turn
    tone_wav(os.path.join(out, "answer2.wav"), 5, rate=8000)             # phone-rate audio
    tone_wav(os.path.join(out, "answer3.wav"), 3, tail_s=0.1)            # no pause at the end: CloseStream gets the last words
    tone_wav(os.path.join(out, "answer2_16k.wav"), 5)                    # for the fake microphone and the Pipecat check
    print("wrote 4 test clips to", out)
