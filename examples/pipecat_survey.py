"""The survey as a Pipecat pipeline, using the pipecat-saidwire plugin (SaidwireSTTService).

    pip install pipecat-saidwire        # Python 3.11+; installs pipecat-ai too
    export SAIDWIRE_API_KEY=...         # free key at https://saidwire.com/dev
    python examples/pipecat_survey.py answer1.wav answer2.wav answer3.wav

Checked 2026-12-02 with pipecat-ai 1.16.0 and pipecat-saidwire 0.1.1 against a local mock server.
NOT checked here: a live Pipecat bot with a real transport, voice and language model.

One 16-bit mono WAV per question in questions.json, all at the same sample rate. The files stand in
for a caller, so the example needs no other accounts. In a live bot, the only Saidwire line is the
same: put `stt` right after `transport.input()` in your Pipeline. When your voice activity detector
says the person stopped talking, the plugin asks for the final transcript and it comes straight back.
"""
import asyncio, csv, json, os, sys, wave

from pipecat.frames.frames import EndFrame, Frame, InputAudioRawFrame, TranscriptionFrame, VADUserStoppedSpeakingFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.workers.runner import WorkerRunner

from pipecat_saidwire import DEFAULT_URL, SaidwireSTTService


class AnswerCollector(FrameProcessor):
    """Keeps the final transcripts heard since the last question."""

    def __init__(self):
        super().__init__()
        self.heard = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            self.heard.append(frame.text.strip())
        await self.push_frame(frame, direction)

    def take(self):
        answer, self.heard = " ".join(self.heard), []
        return answer


def read_wav(path):
    with wave.open(path) as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            sys.exit(f"{path}: need a 16-bit mono WAV")
        return w.getframerate(), w.readframes(w.getnframes())


async def main(paths):
    with open("questions.json") as f:
        questions = json.load(f)
    if len(paths) != len(questions):
        sys.exit(f"questions.json has {len(questions)} questions, so give {len(questions)} WAV files.")
    clips = [read_wav(p) for p in paths]
    rate = clips[0][0]
    if any(r != rate for r, _ in clips):
        sys.exit("All WAV files must have the same sample rate.")

    stt = SaidwireSTTService(base_url=os.environ.get("SAIDWIRE_URL", DEFAULT_URL))   # key from SAIDWIRE_API_KEY
    collector = AnswerCollector()
    worker = PipelineWorker(Pipeline([stt, collector]), params=PipelineParams(audio_in_sample_rate=rate))
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    rows = []

    async def interview():
        await asyncio.sleep(1.0)                                 # let the stream connect
        step = rate // 50 * 2                                    # 20 ms of 16-bit samples
        for q, (_, pcm) in zip(questions, clips):
            print(f"\n{q['text']}")
            for i in range(0, len(pcm), step):                   # the "caller" answers, at normal speed
                await worker.queue_frame(InputAudioRawFrame(audio=pcm[i:i + step], sample_rate=rate, num_channels=1))
                await asyncio.sleep(0.02)
            await worker.queue_frame(VADUserStoppedSpeakingFrame())   # stands in for your voice activity detector
            await asyncio.sleep(1.5)
            rows.append({"id": q["id"], "question": q["text"], "answer": collector.take()})
            print(f"  > {rows[-1]['answer']}")
        await worker.queue_frame(EndFrame())

    await asyncio.gather(runner.run(), interview())
    with open("answers.json", "w") as f:
        json.dump(rows, f, indent=2)
    with open("answers.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=["id", "question", "answer"])
        out.writeheader()
        out.writerows(rows)
    print(f"\nSaved {len(rows)} answers to answers.json and answers.csv")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
