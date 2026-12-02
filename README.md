# Saidwire voice survey starter

A voice survey you can read in one sitting. `survey.py` shows each question, listens on the microphone, streams the audio to [Saidwire](https://saidwire.com) Wire-1 (real-time English speech-to-text), and saves what the person said to `answers.json` and `answers.csv`.

About 70 lines of Python. Two small dependencies. Copy it, change the questions, and build from there.

## Quick start (about 60 seconds)

```bash
git clone https://github.com/SaidwireLLC/saidwire-voice-survey-starter && cd saidwire-voice-survey-starter
pip install -r requirements.txt
export SAIDWIRE_API_KEY=your_key      # free key, no card: https://saidwire.com/dev
python survey.py
```

Answer each question out loud. When you pause, the answer is saved and the next question comes up. Add `--speak` to have the computer read each question aloud before you answer (it uses the voice built into macOS or Linux if there is one, and skips it if not).

Edit `questions.json` to ask your own questions:

```json
[
  {"id": "overall", "text": "How was your visit today?"},
  {"id": "improve", "text": "What is one thing we could do better?"}
]
```

Needs Python 3.10 or newer and a microphone. On Linux, the microphone library needs PortAudio (`sudo apt install libportaudio2`).

## Get a key

Sign up at [saidwire.com/dev](https://saidwire.com/dev). You get 120 free hours and no card is needed. Keep the key in the `SAIDWIRE_API_KEY` environment variable. Never put it in a web page, a mobile app or a commit.

## The facts

- **Price:** $0.25 per audio hour. 120 free hours, no card.
- **Speed:** time to final 22 ms at p95, 1st of 31 (Coval, 7 days to Dec 1, 2026).
- **Accuracy:** word error rate 3.4% on the same test. Accuracy depends on the audio, so try it on your own audio.
- **Language:** English only.
- **Endpoint:** `wss://api.saidwire.com/v1/listen` with the header `Authorization: Token <key>`.
- **Docs:** [saidwire.com/developers](https://saidwire.com/developers)

## How it works

1. Open a WebSocket to `wss://api.saidwire.com/v1/listen` with `encoding=linear16`, the sample rate, `interim_results=true`, `punctuate=true` and `endpointing=800`.
2. Send the microphone audio as binary frames of 16-bit mono PCM, about 50 ms each.
3. Read the JSON messages that come back. A `Results` message has the text at `channel.alternatives[0].transcript`. While `is_final` is false the words can still change. Once `is_final` is true they will not.
4. When `speech_final` is true the person has paused, so that is the answer. Send `{"type": "CloseStream"}` and the stream ends.

## Examples

| File | What it shows | Checked how |
|---|---|---|
| [`examples/survey_from_wav.py`](examples/survey_from_wav.py) | The same survey with a WAV file per answer instead of the microphone. Good for tests and for audio files you already have. | Runs end to end in the tests |
| [`examples/browser/`](examples/browser) | The survey in a web page. The page sends microphone audio to a small relay (`relay.py`), and the relay talks to Saidwire, so the key never sits in the page. There are no short-lived browser tokens, so do not connect to the API from a page directly. | Relay runs end to end in the tests. Page checked in headless Chromium with a made-up microphone |
| [`examples/pipecat_survey.py`](examples/pipecat_survey.py) | The survey as a [Pipecat](https://github.com/pipecat-ai/pipecat) pipeline with `pip install pipecat-saidwire`. | Runs end to end against the mock with pipecat-ai 1.16.0. Not checked in a live bot |
| [`examples/livekit_survey_agent.py`](examples/livekit_survey_agent.py) | A [LiveKit Agents](https://github.com/livekit/agents) voice agent that asks the questions, with `pip install livekit-plugins-saidwire`. | Imports and builds with livekit-agents 1.8.13. **Not run end to end**: it needs your LiveKit account |

```bash
python examples/survey_from_wav.py answer1.wav answer2.wav answer3.wav
python examples/browser/relay.py            # then open http://localhost:8080
python examples/pipecat_survey.py answer1.wav answer2.wav answer3.wav
python examples/livekit_survey_agent.py console
```

## Run the tests

No key, no network and no microphone needed. The tests start a small local server that follows the same streaming protocol and "hears" one word per beep.

```bash
pip install websockets ruff
python tests/run_tests.py
```

`tests/check_frameworks.py` and `tests/browser_check.js` are extra checks for the Pipecat, LiveKit and browser examples. Each file says what it needs at the top.

## Ideas to build next

- **Exit interviews.** A few open questions a departing employee can answer out loud in private.
- **Post-visit feedback.** A QR code on the receipt or the table. Thirty seconds, talk instead of type.
- **Order-taking practice.** New staff say orders back and you check what was heard.
- **Field notes.** Inspectors and technicians talk through a checklist with their hands full.

## Good to know

- Close the stream when the answer is done (this starter does), so you only send the audio you need.
- A stream with no audio for 10 seconds is closed. If your microphone may go quiet, send `{"type": "KeepAlive"}` every few seconds.
- Tell people their answer is being transcribed, and say who gets it.

## Support

Email support@saidwire.com. Docs: [saidwire.com/developers](https://saidwire.com/developers).

## License

MIT. See [LICENSE](LICENSE).
