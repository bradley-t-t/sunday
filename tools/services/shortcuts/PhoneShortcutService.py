#!/usr/bin/env python3
"""Build the iPhone's Sunday shortcuts, signed so the phone will import them. Run on a Mac signed in
to iCloud, since signing goes through Apple.

    tools/services/shortcuts/PhoneShortcutService.py [--stream] [--briefing] [--arm] [--unsigned] [out.shortcut] [base URL]

Plain, it builds the Sunday shortcut: dictate the question, ask <base>/phone with the voice
server's phone key (read from data/phone_key on the host, never printed), and play the WAV. The
base defaults to http://<host.lan_ip>:<host.voice_port> from the profile, the file to
Sunday.shortcut in iCloud Drive. Pass the car gateway's address (https://<pi>.ts.net/car) to use
it away from home.

--stream builds the shortcut that starts talking after the first sentence, for the car gateway:
it asks /phone/stream under a random number of its own and plays the first sentence, then asks
/phone/next and plays each piece until the piece, read as text, is "done".

--briefing builds Sunday Briefing (asks /briefing and plays it) and --arm Sunday Briefing Arm
(asks /briefing/arm and plays nothing), for CarPlay and Driving Focus automations made on the
phone. Their base defaults to the car gateway's Funnel address, their files to ~/Documents/Shortcuts
(or iCloud Drive if that folder is missing).

--unsigned writes the plist without signing, so the Pi can build it and a Mac can sign it.
"""
import importlib.util
import plistlib
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("mtoa_config", HERE.parents[2] / "server" / "constants" / "profiles" / "MTOAConfig.py")
cfg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cfg)

ICLOUD = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
FUNNEL = "https://sunday.tail1f78d7.ts.net/car"
DOCS = Path.home() / "Documents" / "Shortcuts"
args = sys.argv[1:]
stream = "--stream" in args
briefing = "--briefing" in args
arm = "--arm" in args
unsigned = "--unsigned" in args
args = [a for a in args if a not in ("--stream", "--briefing", "--arm", "--unsigned")]


def default_dir() -> Path:
    return DOCS if DOCS.is_dir() else ICLOUD


if briefing or arm:
    name = "Sunday Briefing Arm.shortcut" if arm else "Sunday Briefing.shortcut"
    out_path = Path(args[0]) if args else default_dir() / name
    base = args[1] if len(args) > 1 else FUNNEL
else:
    out_path = Path(args[0]) if args else ICLOUD / "Sunday.shortcut"
    base = args[1] if len(args) > 1 else "http://%s:%s" % (
        cfg.get("host.lan_ip") or cfg.get("host.lan_name"), cfg.get("host.voice_port", 8794))


def read_key() -> str:
    """The voice server's phone key, never printed. Prefer the local file on the Pi."""
    local = Path.home() / "voice-assistant" / "data" / "phone_key"
    if local.is_file():
        return local.read_text().strip()
    got = subprocess.run(["ssh", cfg.get("host.ssh"), "cat ~/voice-assistant/data/phone_key"],
                         capture_output=True, text=True, check=True)
    return got.stdout.strip()


key = read_key()
if not key:
    sys.exit("the host has no phone key yet: deploy the server first")


def output(action: str, name: str) -> dict:
    return {"OutputUUID": action, "Type": "ActionOutput", "OutputName": name}


def text(s: str, attachments: dict | None = None) -> dict:
    """A text field; each ￼ in s is filled by the action output at its offset."""
    return {"Value": {"string": s, "attachmentsByRange": attachments or {}},
            "WFSerializationType": "WFTextTokenString"}


def new_id() -> str:
    return str(uuid.uuid4()).upper()


def key_header() -> dict:
    return {"Value": {"WFDictionaryFieldValueItems": [
        {"WFItemType": 0, "WFKey": text("X-Sunday-Key"), "WFValue": text(key)}]},
        "WFSerializationType": "WFDictionaryFieldValue"}


def fetch(uid: str, url: str, fills: list) -> dict:
    """GET url with the key; each ￼ in url is filled by the next of fills ((action, name))."""
    at, attachments = -1, {}
    for action, name in fills:
        at = url.index("￼", at + 1)
        attachments["{%d, 1}" % at] = output(action, name)
    return {"WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
            "WFWorkflowActionParameters": {"UUID": uid, "WFHTTPMethod": "GET", "ShowHeaders": True,
                                           "WFURL": text(url, attachments), "WFHTTPHeaders": key_header()}}


def play(uid: str) -> dict:
    return {"WFWorkflowActionIdentifier": "is.workflow.actions.playsound",
            "WFWorkflowActionParameters": {"WFInput": {"Value": output(uid, "Contents of URL"),
                                                       "WFSerializationType": "WFTextTokenAttachment"}}}


def dictate(dictated: str, encoded: str) -> list:
    """Dictate the question (action `dictated`), then URL-encode it (action `encoded`)."""
    return [
        {"WFWorkflowActionIdentifier": "is.workflow.actions.dictatetext",
         "WFWorkflowActionParameters": {"UUID": dictated, "WFDictateTextStopListening": "After Pause"}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.urlencode",
         "WFWorkflowActionParameters": {"UUID": encoded, "WFEncodeMode": "Encode",
                                        "WFInput": text("￼", {"{0, 1}": output(dictated, "Dictated Text")})}},
    ]


def plain() -> list:
    """Dictate, ask /phone, play the answer."""
    dictated, encoded, fetched = (new_id() for _ in range(3))
    return dictate(dictated, encoded) + [
        fetch(fetched, base.rstrip("/") + "/phone?text=￼", [(encoded, "URL Encoded Text")]),
        play(fetched),
    ]


def streaming() -> list:
    """Dictate, pick a random number for this answer, play /phone/stream's first sentence, then
    play each /phone/next piece until the server says "done" (at most 40 pieces)."""
    dictated, encoded, sid, first, piece, piece_text = (new_id() for _ in range(6))
    loop, check = new_id(), new_id()
    root = base.rstrip("/")
    return dictate(dictated, encoded) + [
        {"WFWorkflowActionIdentifier": "is.workflow.actions.number.random",
         "WFWorkflowActionParameters": {"UUID": sid, "WFRandomNumberMinimum": 100000000,
                                        "WFRandomNumberMaximum": 999999999}},
        fetch(first, root + "/phone/stream?sid=￼&text=￼",
              [(sid, "Random Number"), (encoded, "URL Encoded Text")]),
        play(first),
        {"WFWorkflowActionIdentifier": "is.workflow.actions.repeat.count",
         "WFWorkflowActionParameters": {"GroupingIdentifier": loop, "WFControlFlowMode": 0, "WFRepeatCount": 40}},
        fetch(piece, root + "/phone/next?sid=￼", [(sid, "Random Number")]),
        # If compares only text, and compared directly with Contents of URL (a file) the phone
        # drops "done" on import; so the piece is read as text first (Get Text from Input).
        {"WFWorkflowActionIdentifier": "is.workflow.actions.detect.text",
         "WFWorkflowActionParameters": {"UUID": piece_text,
                                        "WFInput": {"Value": output(piece, "Contents of URL"),
                                                    "WFSerializationType": "WFTextTokenAttachment"}}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
         "WFWorkflowActionParameters": {
             "GroupingIdentifier": check, "WFControlFlowMode": 0, "WFCondition": 4,
             "WFConditionalActionString": "done",
             "WFInput": {"Type": "Variable", "Variable": {"Value": output(piece_text, "Text"),
                                                          "WFSerializationType": "WFTextTokenAttachment"}}}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.exit", "WFWorkflowActionParameters": {}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
         "WFWorkflowActionParameters": {"GroupingIdentifier": check, "WFControlFlowMode": 1}},
        play(piece),
        {"WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
         "WFWorkflowActionParameters": {"GroupingIdentifier": check, "WFControlFlowMode": 2, "UUID": new_id()}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.repeat.count",
         "WFWorkflowActionParameters": {"GroupingIdentifier": loop, "WFControlFlowMode": 2, "UUID": new_id()}},
    ]


def briefing_actions() -> list:
    """GET /briefing and play the WAV, or GET /briefing/arm with no sound."""
    fetched = new_id()
    root = base.rstrip("/")
    if arm:
        return [fetch(fetched, root + "/briefing/arm", [])]
    return [fetch(fetched, root + "/briefing", []), play(fetched)]


actions = briefing_actions() if (briefing or arm) else streaming() if stream else plain()
workflow = {
    "WFWorkflowActions": actions,
    "WFWorkflowClientVersion": "2302.0.4",
    "WFWorkflowMinimumClientVersion": 900,
    "WFWorkflowMinimumClientVersionString": "900",
    "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4282601983, "WFWorkflowIconGlyphNumber": 59511},
    "WFWorkflowImportQuestions": [],
    "WFWorkflowInputContentItemClasses": [],
    "WFWorkflowOutputContentItemClasses": [],
    "WFWorkflowTypes": [],
    "WFQuickActionSurfaces": [],
    "WFWorkflowHasShortcutInputVariables": False,
}

with tempfile.TemporaryDirectory() as d:
    raw = Path(d) / out_path.name
    raw.write_bytes(plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if unsigned:
        out_path.write_bytes(raw.read_bytes())
    else:
        subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(raw), "--output", str(out_path)],
                       check=True)
if arm:
    how = "arms the truck briefing (no sound)"
elif briefing:
    how = "plays the truck briefing"
else:
    how = "plays the answer"
extra = " a sentence at a time" if stream else ""
signed = " (unsigned)" if unsigned else ""
print(f"{out_path}: asks {base} and {how}{extra}{signed}")
