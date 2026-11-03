#!/usr/bin/env python3
"""Build the iPhone's Sunday shortcut, signed so the phone will import it.

The shortcut dictates his question, asks the voice server's /phone with the key the server
made (data/phone_key on the host, read over ssh and never printed), and plays the WAV that
comes back. A Vocal Shortcut that hears "Sunday" runs it. Run on a Mac signed in to iCloud,
since signing goes through Apple:

    tools/phone_shortcut.py [out.shortcut] [http://<host>:8794]

The file defaults to Sunday.shortcut in iCloud Drive, where the phone's Files app finds it,
and the address to host.lan_ip and host.voice_port from the profile.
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
out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ICLOUD / "Sunday.shortcut"
base = sys.argv[2] if len(sys.argv) > 2 else "http://%s:%s" % (
    cfg.get("host.lan_ip") or cfg.get("host.lan_name"), cfg.get("host.voice_port", 8794))
key = subprocess.run(["ssh", cfg.get("host.ssh"), "cat ~/voice-assistant/data/phone_key"],
                     capture_output=True, text=True, check=True).stdout.strip()
if not key:
    sys.exit("the host has no phone key yet: deploy the server first")


def output(action: str, name: str) -> dict:
    return {"OutputUUID": action, "Type": "ActionOutput", "OutputName": name}


def text(s: str, attachments: dict | None = None) -> dict:
    """A text field; each ￼ in s is filled by the action output at its offset."""
    return {"Value": {"string": s, "attachmentsByRange": attachments or {}},
            "WFSerializationType": "WFTextTokenString"}


dictated, encoded, fetched = (str(uuid.uuid4()).upper() for _ in range(3))
url = base.rstrip("/") + "/phone?text="
actions = [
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
    unsigned = Path(d) / out_path.name
    unsigned.write_bytes(plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(unsigned), "--output", str(out_path)],
                   check=True)
print(f"{out_path}: asks {base} and plays the answer")
