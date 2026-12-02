"""Test stand-in for the sounddevice package: it plays WAV files instead of a real microphone.

FAKE_MIC_WAVS lists the files (os.pathsep between them); each new stream plays the next one, then silence.
"""
import os
import threading
import time
import wave

_paths = os.environ["FAKE_MIC_WAVS"].split(os.pathsep)
_opened = 0


class RawInputStream:
    def __init__(self, samplerate, channels, dtype, blocksize, callback):
        global _opened
        with wave.open(_paths[_opened % len(_paths)]) as w:
            assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (samplerate, channels, 2) and dtype == "int16"
            self.pcm = w.readframes(w.getnframes())
        _opened += 1
        self.step, self.period, self.callback, self.stop = blocksize * 2, blocksize / samplerate, callback, threading.Event()

    def _run(self):
        start, n = time.monotonic(), 0
        while not self.stop.is_set():
            block = self.pcm[n * self.step:(n + 1) * self.step].ljust(self.step, b"\0")
            self.callback(block, self.step // 2, None, None)
            n += 1
            time.sleep(max(0.0, start + n * self.period - time.monotonic()))

    def __enter__(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
