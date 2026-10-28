# Sunday Voice

A voice assistant on a ThirdReality speaker cube, with the brain on a Raspberry Pi at home. Say "Sunday", ask something, and Claude answers out loud. Speech recognition and the default voice run on the Pi. No Home Assistant, no cloud speech service.

<details>
<summary>What it does</summary>

- Listens for "Sunday" on the cube, with echo cancellation so it can hear you while it's talking
- Transcribes on the Pi (Parakeet through sherpa-onnx) and answers through Claude Code, which remembers the conversation
- Speaks with Kokoro (or a Piper voice, if you set one in `deploy/voice.conf`), and can switch to an ElevenLabs voice when you ask
- Checks each answer before saying it, so it doesn't repeat itself, read out error text, or call unfinished work done
- Ignores coughs and the TV. It only answers its name followed by real words, and it learns your voice
- "Stop" stops it, and a correction ("no, I meant...") redirects it mid-answer
- A desktop app for Mac and Windows shows what it heard and what it's doing, and puts longer answers on screen. On the Mac it listens for "Sunday" too

Any computer with a mic and a speaker can be one more ear (`clients/mic_ear.py`).

It's built for my house, so the setup assumes my hardware: the cube, a Raspberry Pi and a Mac. Cube agent in `cube/`, Pi side in `server/`, desktop app in `popup/`, deploy scripts in `deploy/`.

</details>

<details>
<summary>How it works</summary>

**Cube** (`cube/sunday_cube.py`). Runs microWakeWord for "Sunday". Reads both mics plus the speaker reference from the ALSA loopback `hw:0,4`, so SpeexDSP can cancel its own voice. Streams cleaned 16 kHz audio to the Pi while listening and plays 48 kHz replies on `hw:0,1`. A sentence starts once 0.3 s is queued. If the network falls behind, playback pauses instead of playing scraps.

**Pi** (`server/voice_server.py`, port 8794).

- Silero VAD finds the end of speech, then Parakeet TDT 0.6B (int8, sherpa-onnx) transcribes locally.
- Claude Code on the Pi answers, with the last six exchanges from `memory.sqlite3` in front of each question.
- Kokoro speaks each clause as soon as it's written. In ElevenLabs mode, a clause the cloud voice can't start in time falls back to Kokoro. A slow API never means dead air.

**Gates between the model and the speaker.** Each one is cheap code first, and a Haiku judge only for what code can't settle. The judges are started ahead of time, so a verdict takes about a second.

- `speech_gate.py`: six rules (don't give up without trying another route, don't point to a screen instead of answering, speak as one assistant, don't call work in progress done, don't state a fact no live check this turn backs, never read machine text). Machine text (tracebacks, exit codes, paths) is refused in code, before any judge. A failed answer goes back for a rewrite. Nothing is said in the meantime.
- `repeat_guard.py`: sits in the one function every line goes through on its way to a speaker, so nothing gets said twice since the last question, no matter what produced it. Exact, near-exact and substring repeats are caught in code. A restatement in other words only goes to the judge when enough of its content words were already said.
- `barge.py`: talking over Sunday turns it down instead of stopping it, then sorts what you said into stop, redirect or continue. Its own voice leaking through the echo canceller gets matched word by word against what it was playing, and dropped.
- `speaker_id.py`: scores every wake against a TitaNet-small voiceprint. It starts in shadow mode and switches itself to enforcing once it has enough samples and the held-out ones clear the threshold.

Every judge fails open and logs it. A gate that can't reach its judge never makes Sunday go silent.

</details>

<details>
<summary>Running it</summary>

Hosts and names come from a profile file: `~/.claude/profile/mtoa.json`, `~/.config/mtoa/mtoa.json`, or whatever `MTOA_CONFIG` points to. The server also needs a [Tether](https://github.com/bradley-t-t/tether) checkout next to this repo, which it uses to check replies.

```sh
deploy/deploy-server.sh                        # push the brain to the Pi and restart it
deploy/deploy-cube.sh                          # push the agent to the cube and restart it
tools/ask "What's the weather like on Mars?"   # ask the brain from the Mac
```

`deploy-server.sh` runs the replay tests first and copies nothing if they fail.

Build the desktop app with `npm run dist:mac` or `npm run dist:win` in `popup/`.

To use another computer as an ear:

```sh
pip install numpy sounddevice websockets pymicro-wakeword
SUNDAY_EAR_DEVICE=kitchen python3 clients/mic_ear.py
```

Don't read `/dev/mtd0` or `/dev/mtd1` on the cube. A raw read of the bootloader locks the flash controller until a power cycle.

</details>

<details>
<summary>Configuration</summary>

| Variable | What it does |
| --- | --- |
| `VOICE_HOST` | Pi to deploy to (default: `host.ssh` in the profile) |
| `TETHER_DIR` | Tether checkout (default `../tether`) |
| `VOICE_TTS` | Local voice model, set in `deploy/voice.conf` |
| `SUNDAY_EAR_SERVER` | Brain address for `mic_ear.py` (default: from the profile) |
| `SUNDAY_EAR_DEVICE` | Name the ear goes by (default `mic`) |
| `SUNDAY_EAR_INPUT`, `SUNDAY_EAR_OUTPUT` | Mic and speaker for `mic_ear.py`, by number or name |
| `SUNDAY_EAR_DUPLEX=1` | Keeps listening while it talks, for speakerphones that cancel their own echo |

The other voice, model and timing settings are environment variables at the top of `server/voice_server.py`. The personality is `server/system_prompt.md`.

</details>

<details>
<summary>Tests</summary>

```sh
python3 server/selftest_replay.py --offline
```

Most modules in `server/` have their own `selftest` or `check` command too, like `python3 server/spoken.py check`.

`server/selftest_mac_wake.py` replays real Mac wakes through the brain on the Pi. Background talk never gets an answer, and "Sunday" followed by a question always does. Deploys stop if it fails:

```sh
cd ~/voice-assistant && VOICE_DATA=$(mktemp -d) venv/bin/python selftest_mac_wake.py
```

</details>

Built with Python, sherpa-onnx, Kokoro and Piper on the Pi, and Electron for the desktop app.
