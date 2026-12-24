"""Running a script on the machine a chat lives on (a Mac over ssh, or this host), and naming folders as the Mac does."""
import json
import os
import shlex
import subprocess

from constants.profiles import OwnerConfig as owner_config
from services.transcripts import TranscriptService as transcripts
from utils.commands.CommandUtility import ssh_argv
from utils.environments.EnvironmentUtility import machine_env

MACS = dict(transcripts.MACS)     # the ssh name of each Mac a chat can live on


def on(machine: str, script: str, timeout: int) -> subprocess.CompletedProcess:
    """Run a shell script on the chat's machine. Claude Code on the Mac can't reach its keychain over
    SSH, so the Pi's token goes over stdin (never the command line) for that one command."""
    if machine in MACS:
        remote = ("IFS= read -r CLAUDE_CODE_OAUTH_TOKEN; export CLAUDE_CODE_OAUTH_TOKEN; exec zsh -lc "
                  + shlex.quote(script))
        cmd = ssh_argv(MACS[machine], remote)
        # A Claude Code Bash tool may not pass its own login through: then it is the Pi's env file's.
        token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "") or machine_env("CLAUDE_CODE_OAUTH_TOKEN")
        return subprocess.run(cmd, input=token + "\n", capture_output=True, text=True, timeout=timeout)
    return subprocess.run(["bash", "-lc", script], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


def resume(cwd, sid: str, message: str) -> str:
    """The shell script that puts a message to a chat headless, in its own folder."""
    return (f"cd {shlex.quote(cwd or '~')} && claude -p --resume {sid} "
            f"--permission-mode bypassPermissions --output-format json {shlex.quote(message)} < /dev/null")


def last_json(p):
    return json.loads(p.stdout.strip().splitlines()[-1])


def on_mac(folder: str) -> str:
    """The folder as the Mac names it. A path arrives with this host's home already expanded, which
    the Mac doesn't have, so that home (or a ~) becomes the Mac's."""
    mac, host = owner_config.get("desk.home", "").rstrip("/"), owner_config.get("host.home", "").rstrip("/")
    folder = folder.strip()
    if mac and folder in ("~", "$HOME"):
        return mac
    if mac and folder.startswith(("~/", "$HOME/")):
        return mac + "/" + folder.split("/", 1)[1]
    if mac and host and (folder == host or folder.startswith(host + "/")):
        return mac + folder[len(host):]
    return folder
