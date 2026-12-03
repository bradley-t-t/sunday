#!/usr/bin/env python3
"""The one place a machine's own names live.

Who the owner is, which GitHub owners count as theirs, where the host is, what
the assistant is called: everything a tool, a guard, a host service or the voice
server needs to know about the person running it is read from one JSON file.

The file is the first of these that exists:

  $MTOA_CONFIG                     an explicit path, which is how a case suite
                                   hands a tool its fixture
  ~/.claude/profile/mtoa.json      the profile the setup sync carries to every
                                   machine
  ~/.config/mtoa/mtoa.json         a host that holds no ~/.claude

A key the file does not set falls back to DEFAULTS, which name nobody. A value
that is still empty after that means the feature it drives is not set up here,
and the caller stands that feature down rather than guessing.

  MTOAConfig.py get <key> [default]   print one value by dotted key; a list or
                                       an object prints as JSON, a missing or
                                       empty value prints the default or nothing
  MTOAConfig.py path                  print the file in use, or nothing
  MTOAConfig.py show                  print the merged settings as JSON
  MTOAConfig.py render <file> [name]  print a prompt file with the profile's
                                       values filled in, and the passages the
                                       profile keeps for routine <name>

This file is copied verbatim beside the host services and the voice server, so
it imports nothing outside the standard library and nothing beside itself.
"""
import copy
import json
import os
import sys
from pathlib import Path

DEFAULTS = {
    "user": {
        "name": "",
        "email": "",
        # The identity commits are made under on the host.
        "git_name": "",
        "git_email": "",
        # The words a prompt uses for the owner. A profile sets its own; these
        # read correctly for anyone.
        "pronouns": {"subject": "they", "object": "them", "possessive": "their"},
    },
    "assistant": {"name": "Sunday", "wake_word": "sunday"},
    "github": {
        # Owners whose repositories follow the one-branch (main) workflow. Anything
        # else is somebody else's and is left alone.
        "owners": [],
        # The private repository the setup sync reconciles ~/.claude against.
        "mirror": "",
        # Where the host files tickets and the routines read them back.
        "tickets": "",
        # A repository whose deploys are watched under a different slug.
        "elsewhere": {},
    },
    "host": {
        # How this machine reaches the always-on host: ssh alias, public URL, service
        # account and home, and the voice server's port.
        "ssh": "",
        "url": "",
        "user": "",
        "home": "",
        "lan_name": "",
        "lan_ip": "",
        "tailnet_ip": "",
        "voice_port": 8794,
        # What the public status page calls everything behind the sites.
        "status_name": "Cloud Services",
    },
    # Outreach tables the attention board watches, where there are any.
    "outreach": {"supabase_url": ""},
    # The owner's computer as the host reaches it (ssh alias, home), and the session id of
    # the chat there that takes voice work, found by id whatever its title.
    "desk": {"ssh": "", "home": "", "session": ""},
    # The owner's other computer, when there is one (an ssh alias and the Python it
    # runs), whose Claude chats join the list the voice server keeps (ChatService.py).
    "pc": {"ssh": "", "python": "python"},
    # Where routine mail goes out from, and the credential name its key is kept
    # under. It only ever goes to user.email.
    "notify": {"slack_channel": "", "mail_from": "", "mail_credential": "resend-api-key"},
    "secrets": {"backend": "env"},
    # The studio or agency the owner builds sites under, when there is one: its
    # own site, the checkout that holds it, and the bar every client site carries.
    "agency": {},
    "desktop": {"keep_folders": []},
    # Words the voice says wrong as written: [{"name", "pattern", "say"}], where
    # `pattern` is a regular expression whose group `w` is the word.
    "voice": {"pronounce": []},
}

_CACHE = {}


def candidates():
    explicit = os.environ.get("MTOA_CONFIG")
    if explicit:
        return [Path(explicit).expanduser()]
    home = Path.home()
    return [home / ".claude" / "profile" / "mtoa.json",
            home / ".config" / "mtoa" / "mtoa.json"]


def path():
    """The settings file in use, or None where none exists."""
    for candidate in candidates():
        if candidate.is_file():
            return candidate
    return None


def _merge(base, over):
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load():
    """DEFAULTS with the settings file over them, reread when the file changes. A file that won't
    parse is reported once and ignored, so a typo can't break the hook that runs on every tool call."""
    found = path()
    key = None
    if found is not None:
        try:
            key = (str(found), found.stat().st_mtime_ns)
        except OSError:
            found = None
    if key in _CACHE:
        return copy.deepcopy(_CACHE[key])
    merged = copy.deepcopy(DEFAULTS)
    if found is not None:
        try:
            data = json.loads(found.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _merge(merged, data)
        except (OSError, ValueError) as problem:
            sys.stderr.write("mtoa_config: %s is unreadable (%s); using defaults\n"
                             % (found, problem))
    _CACHE.clear()
    _CACHE[key] = merged
    return copy.deepcopy(merged)


def get(key, default=None):
    """One value by dotted key, or `default` where it is missing or empty."""
    node = load()
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    if node in (None, "", [], {}):
        return default
    return node


def owners():
    """The GitHub owners as slug prefixes, ready for str.startswith."""
    return tuple(o.strip().rstrip("/") + "/" for o in (get("github.owners") or [])
                 if o and o.strip())


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def render(text, extra=None):
    """Fill each {key} of `values` below, plus `extra`, into text; {Key} fills capitalized. Only these
    exact tokens change, so braces in code or JSON are left alone."""
    pron = get("user.pronouns") or {}
    values = {
        "user": get("user.name") or "the owner",
        "assistant": get("assistant.name") or "Sunday",
        "he": pron.get("subject") or "they",
        "him": pron.get("object") or "them",
        "his": pron.get("possessive") or "their",
        "git_name": get("user.git_name") or get("user.name") or "",
        "git_email": get("user.git_email") or get("user.email") or "",
        "tickets": get("github.tickets") or "",
        "mirror": get("github.mirror") or "",
        "host_ssh": get("host.ssh") or "",
        "host_lan": get("host.lan_name") or get("host.ssh") or "",
        "host_url": get("host.url") or "",
        "host_home": get("host.home") or str(Path.home()),
        "desk_ssh": get("desk.ssh") or "",
        "pc_ssh": get("pc.ssh") or "",
        "agency": get("agency.name") or "",
        "agency_domain": get("agency.domain") or "",
    }
    values.update(extra or {})
    for name, value in values.items():
        text = text.replace("{%s}" % name, str(value))
        cap = "{%s}" % _cap(name)
        if cap in text:
            text = text.replace(cap, _cap(str(value)))
    return text


def _print(value):
    if isinstance(value, (dict, list)):
        print(json.dumps(value))
    elif value is not None:
        print(value)


def main(argv):
    verb = argv[1] if len(argv) > 1 else ""
    if verb == "get" and len(argv) >= 3:
        _print(get(argv[2], argv[3] if len(argv) > 3 else None))
        return 0
    if verb == "path":
        found = path()
        if found:
            print(found)
        return 0 if found else 1
    if verb == "show":
        print(json.dumps(load(), indent=2))
        return 0
    if verb == "render" and len(argv) >= 3:
        # A routine's prompt with every placeholder filled, including its own
        # passages from the profile (`routines.<name>`).
        try:
            text = Path(argv[2]).read_text(encoding="utf-8")
        except OSError as problem:
            sys.stderr.write("mtoa_config: cannot read %s (%s)\n" % (argv[2], problem))
            return 1
        own = get("routines.%s" % argv[3]) if len(argv) > 3 else None
        extra = {k: v for k, v in (own or {}).items() if isinstance(v, str)}
        sys.stdout.write(render(text, extra))
        return 0
    sys.stderr.write(__doc__.split("\n\n", 4)[-1] + "\n")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
