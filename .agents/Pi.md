# The Pi and the cube as machines

## What sets up the Pi

- `deploy/pi/`: settings files at the paths they have on the machine, and `packages.txt`, the packages
  installed by hand. `deploy/deploy-pi.sh` puts both in place and changes nothing that already matches.
- A setting changed on the Pi by hand goes into `deploy/pi/` in the same piece of work.
- Swap is compressed memory (`dev-zram0.swap`), so no private chat reaches the card. Never add a swap file, encrypted
  or not: one behind `dm-crypt` hung the Pi while memory was short.
- `deploy/*.service` are the services this repo owns. The deploy scripts fill in `@USER@` and `@HOME@`.
- The crontab, the error reporter, the uptime monitor and the device guard belong to the `intelligence`
  repo, whose `routine-install.sh` installs them. The credential vault is `cryptofort`.

## Never in this repo

- Network addresses, Wi-Fi, SSH and sudo settings, the Pi-hole container's settings, account names, keys
  and phone numbers. What the code needs of them it reads through `OwnerConfig.py` or from a file on the machine.
- `~/live-agent/instructions.md` and `assist.md`, the website assistant's prompts: it is told never to
  reveal them. `deploy/deploy-site.sh` stops when either is missing.
- The cube's factory files and firmware: they belong to ThirdReality, Amlogic and their suppliers.

## Rebuilding the Pi

1. Raspberry Pi OS 64-bit (Debian 12) with the user `sunday`, then add the NodeSource, Docker and
   Tailscale package sources and join the tailnet.
2. Clone this repo and run `deploy/deploy-pi.sh`.
3. Put back `~/.config/owner/owner.json`, `~/.claude/config/machine.env` and the private files in `~/live-agent`.
4. Copy the jobs in `ops/` to `~/bin`: the autodeploy only refreshes copies already there.
5. Run `deploy/deploy-server.sh`, then `~/bin/voice-autodeploy.sh --force` for the rest. Exit 75 means
   another run, or an iPhone install or replay it started, is still going: run it again when that ends.

## Rebuilding the cube

A factory reset leaves ThirdReality's system. Give it Wi-Fi and the SSH key, then run
`deploy/deploy-cube.sh`. It needs the factory's Python and `pymicro_wakeword`, which
`deploy/cube/retire-factory.sh` keeps along with the wake word library.

`cube/constants/wakes/stop.tflite` is the "stop" model from `OHF-Voice/linux-voice-assistant`, under the
Apache 2.0 license. Keep its credit in `stop.json`.
