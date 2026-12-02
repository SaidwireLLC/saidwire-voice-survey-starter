"""A LiveKit voice agent that asks the survey questions and hears the answers through Saidwire,
using the livekit-plugins-saidwire plugin (saidwire.STT).

    pip install "livekit-agents[silero]" livekit-plugins-saidwire
    export SAIDWIRE_API_KEY=...          # free key at https://saidwire.com/dev
    export LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
    export LIVEKIT_LLM_MODEL=... LIVEKIT_TTS_MODEL=... LIVEKIT_TTS_VOICE=...
    python examples/livekit_survey_agent.py console      # talk to it in your terminal

NOT RUN END TO END HERE. It needs a LiveKit account and a voice, which this starter's tests do not use.
Checked 2026-12-02 with livekit-agents 1.8.13 and livekit-plugins-saidwire 0.1.1: the file imports,
saidwire.STT() builds, and the event and field names below exist. The agent setup follows the example
that ships with the plugin. Try it on your own account before you rely on it.

The language model and the voice go through LiveKit Inference, so only LiveKit credentials are needed
for them. The only Saidwire line is `stt=saidwire.STT()`. Every final thing the person says is added
to answers_livekit.jsonl, one line each, in order.
"""
import json
import os

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, inference
from livekit.plugins import saidwire, silero

with open("questions.json") as f:
    QUESTIONS = [q["text"] for q in json.load(f)]


class Surveyor(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are running a short spoken survey. Ask these questions one at a time, in order, "
                "exactly as written. After each answer say a brief thank you and move on. Do not give "
                "opinions or advice. After the last answer, thank the person and say goodbye. "
                "Your replies are spoken aloud, so keep them short and plain. Questions: "
                + " | ".join(QUESTIONS)
            ),
        )

    async def on_enter(self) -> None:
        self.session.generate_reply(instructions="Say hello in one sentence, then ask question one.")


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        stt=saidwire.STT(),  # reads SAIDWIRE_API_KEY
        vad=silero.VAD.load(),
        llm=inference.LLM(os.environ["LIVEKIT_LLM_MODEL"]),
        tts=inference.TTS(os.environ["LIVEKIT_TTS_MODEL"], voice=os.environ["LIVEKIT_TTS_VOICE"]),
    )

    @session.on("user_input_transcribed")
    def save_answer(event) -> None:
        if event.is_final and event.transcript.strip():
            with open("answers_livekit.jsonl", "a") as out:
                out.write(json.dumps({"said": event.transcript.strip()}) + "\n")

    await session.start(agent=Surveyor(), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
