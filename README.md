# Sunday Voice

A voice assistant on a ThirdReality speaker cube, with its brain on a Raspberry Pi at home. Say "Sunday", ask something, and Claude answers out loud. Speech recognition and the default voice run on the Pi, with no Home Assistant and no cloud speech service.

<details>
<summary>What it does</summary>

- Listens for "Sunday" on the cube, with echo cancellation so it can hear you while it's talking
- Transcribes on the Pi (Parakeet through sherpa-onnx) and answers through Claude Code, which remembers the conversation
- Speaks with Kokoro (or a Piper voice, if you set one in `deploy/voice.conf`), and can switch to an ElevenLabs voice when you ask
- Checks each answer before saying it, so it doesn't repeat itself, read out error text, or call unfinished work done
- Ignores coughs and the TV: it answers only when it hears its name and real words, and it learns your voice
- "Stop" stops it, and a correction ("no, I meant...") redirects it mid-answer
- A desktop app for Mac and Windows shows what it heard and what it's doing, and puts longer answers on screen. On the Mac it listens for "Sunday" too

Any computer with a mic and a speaker can be one more ear (`clients/mic_ear.py`).

I built it for my own home, so the setup assumes my hardware: the cube, a Raspberry Pi and a Mac. The cube agent is in `cube/`, the Pi side in `server/`, the desktop app in `popup/` and the deploy scripts in `deploy/`.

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

Don't read `/dev/mtd0` or `/dev/mtd1` on the cube. A raw read of the bootloader locks the flash controller until you power-cycle it.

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

</details>

Built with Python, sherpa-onnx, Kokoro and Piper on the Pi, and Electron for the desktop app.
