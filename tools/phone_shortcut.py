#!/usr/bin/env python3
"""Build the iPhone's Sunday shortcut, signed so the phone will import it.

The shortcut dictates his question, asks the voice server's /phone with the key the server
made (data/phone_key on the host, read over ssh and never printed), and plays the WAV that
comes back. A Vocal Shortcut that hears "Sunday" runs it. Run on a Mac signed in to iCloud,
since signing goes through Apple:

    tools/phone_shortcut.py [--stream] [--briefing] [--unsigned] [out.shortcut] [http://<host>:8794]

The file defaults to Sunday.shortcut in iCloud Drive, where the phone's Files app finds it,
and the address to host.lan_ip and host.voice_port from the profile.

--stream builds the shortcut that starts talking after the first sentence, for the truck
gateway (intelligence, services/sunday-car), whose address it takes, e.g.
https://<pi>.ts.net/car. Shortcuts can't play audio while it downloads, so it asks
/phone/stream for the first sentence under a random number of its own, plays it, then asks
/phone/next for each piece after it and plays that, until the piece, read as text, is "done".

--briefing builds the Sunday Briefing shortcut, which asks /briefing on that same gateway
and plays the short spoken summary (weather, calendar, due follow-ups, notable truck
status). It does not dictate. The address defaults to https://sunday.tail1f78d7.ts.net/car
and the file to Sunday Briefing.shortcut in iCloud Drive. The iPhone still needs a
Personal Automation (When CarPlay Connects → Run Shortcut "Sunday Briefing", Ask Before
Running off); that cannot be created from here. --unsigned writes the shortcut plist
without signing, so the Pi can build it and a Mac can sign it.
"""
import importlib.util
import plistlib
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("mtoa_config", HERE.parent / "server" / "mtoa_config.py")
cfg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cfg)

ICLOUD = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
FUNNEL = "https://sunday.tail1f78d7.ts.net/car"
args = sys.argv[1:]
stream = "--stream" in args
briefing = "--briefing" in args
unsigned = "--unsigned" in args
args = [a for a in args if a not in ("--stream", "--briefing", "--unsigned")]
if briefing:
    out_path = Path(args[0]) if args else ICLOUD / "Sunday Briefing.shortcut"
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


def streaming() -> list:
    """Dictate, pick a random number for this answer, play /phone/stream's first sentence, then
    play each /phone/next piece until the server says "done" (at most 40 pieces)."""
    dictated, encoded, sid, first, piece, piece_text = (new_id() for _ in range(6))
    loop, check = new_id(), new_id()
    root = base.rstrip("/")
    return [
        {"WFWorkflowActionIdentifier": "is.workflow.actions.dictatetext",
         "WFWorkflowActionParameters": {"UUID": dictated, "WFDictateTextStopListening": "After Pause"}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.urlencode",
         "WFWorkflowActionParameters": {"UUID": encoded, "WFEncodeMode": "Encode",
                                        "WFInput": text("￼", {"{0, 1}": output(dictated, "Dictated Text")})}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.number.random",
         "WFWorkflowActionParameters": {"UUID": sid, "WFRandomNumberMinimum": 100000000,
                                        "WFRandomNumberMaximum": 999999999}},
        fetch(first, root + "/phone/stream?sid=￼&text=￼",
              [(sid, "Random Number"), (encoded, "URL Encoded Text")]),
        play(first),
        {"WFWorkflowActionIdentifier": "is.workflow.actions.repeat.count",
         "WFWorkflowActionParameters": {"GroupingIdentifier": loop, "WFControlFlowMode": 0, "WFRepeatCount": 40}},
        fetch(piece, root + "/phone/next?sid=￼", [(sid, "Random Number")]),
        # If can only compare text to "done", and Contents of URL is a file: compared directly, the
        # phone drops the "done" on import and the step is left without a value. So the piece is
        # read as text first (Get Text from Input) and that is compared.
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
    """Just GET /briefing and play the WAV. No dictate."""
    fetched = new_id()
    root = base.rstrip("/")
    return [fetch(fetched, root + "/briefing", []), play(fetched)]


dictated, encoded, fetched = (str(uuid.uuid4()).upper() for _ in range(3))
url = base.rstrip("/") + "/phone?text="
actions = briefing_actions() if briefing else streaming() if stream else [
    {"WFWorkflowActionIdentifier": "is.workflow.actions.dictatetext",
     "WFWorkflowActionParameters": {"UUID": dictated, "WFDictateTextStopListening": "After Pause"}},
    {"WFWorkflowActionIdentifier": "is.workflow.actions.urlencode",
     "WFWorkflowActionParameters": {"UUID": encoded, "WFEncodeMode": "Encode",
                                    "WFInput": text("￼", {"{0, 1}": output(dictated, "Dictated Text")})}},
    {"WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
     "WFWorkflowActionParameters": {
         "UUID": fetched, "WFHTTPMethod": "GET", "ShowHeaders": True,
         "WFURL": text(url + "￼", {"{%d, 1}" % len(url): output(encoded, "URL Encoded Text")}),
         "WFHTTPHeaders": {"Value": {"WFDictionaryFieldValueItems": [
             {"WFItemType": 0, "WFKey": text("X-Sunday-Key"), "WFValue": text(key)}]},
             "WFSerializationType": "WFDictionaryFieldValue"}}},
    {"WFWorkflowActionIdentifier": "is.workflow.actions.playsound",
     "WFWorkflowActionParameters": {"WFInput": {"Value": output(fetched, "Contents of URL"),
                                                "WFSerializationType": "WFTextTokenAttachment"}}},
]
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
how = "the truck briefing" if briefing else "the answer"
extra = " a sentence at a time" if stream else ""
signed = " (unsigned)" if unsigned else ""
print(f"{out_path}: asks {base} and plays {how}{extra}{signed}")
