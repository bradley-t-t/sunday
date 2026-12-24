#!/usr/bin/env python3
"""Truck commands through the Uconnect cloud: status|start|stop|lock|unlock|horn|where. Always prints one
JSON object with a spoken "say". Uconnect's status can be days stale, so status also weighs recent confirmed commands."""
import asyncio
import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services.trucks.TruckEventService import (load_briefing_times, load_local_events, merge_events,
                                               parse_notifications, record_event, remember_status)
from utils.cars.CarUtility import HERE, HOME
from utils.trucks.TruckStatusUtility import infer_state, status_fields, status_line

VENV_PYTHON = HERE / "venv" / "bin" / "python"
WITH_CREDENTIAL = HOME / "bin" / "with-credential.py"
CREDENTIALS = {"uconnect-email": "UCONNECT_EMAIL", "uconnect-password": "UCONNECT_PASSWORD",
               "uconnect-pin": "UCONNECT_PIN"}
WRAPPED = "SUNDAY_TRUCK_WRAPPED"
RELOGGED = "SUNDAY_TRUCK_RELOGGED"
# The truck usually confirms in 10 to 40 seconds and the phone gives up after about a minute, so
# past this a command is reported as sent rather than waited on. CarRoutine.py sets it per command.
CONFIRM_S = float(os.environ.get("SUNDAY_TRUCK_CONFIRM_S", "35"))

ACTIONS = {
    "start": ("COMMAND_ENGINE_ON", "The truck's started.", "starting the truck"),
    "stop": ("COMMAND_ENGINE_OFF", "The truck's off.", "turning the truck off"),
    "lock": ("COMMAND_DOORS_LOCK", "The truck's locked.", "locking the truck"),
    "unlock": ("COMMAND_DOORS_UNLOCK", "The truck's unlocked.", "unlocking the truck"),
    "horn": ("COMMAND_LIGHTS_HORN", "Horn and lights, done.", "honking the horn"),
}


def configured():
    return all(os.environ.get(v) for v in CREDENTIALS.values())


def wrap(argv):
    """Run again under the venv's python, reading the login from the vault on the way only when this
    process was not started with one. Returns when both are already right, so a caller that holds the
    login in its own environment -- the car gateway does -- spends nothing on the vault per command.
    Reading all three credentials costs 1.3-2.1s on the Pi, most of a 3-second spoken answer."""
    if os.environ.get(WRAPPED):
        return
    python = str(VENV_PYTHON if VENV_PYTHON.is_file() else sys.executable)
    want_login = not configured() and WITH_CREDENTIAL.is_file()
    if not want_login and python == sys.executable:
        return
    os.environ[WRAPPED] = "1"
    again = [python, str(Path(__file__).resolve())] + argv
    if not want_login:
        os.execv(python, again)
    pairs = ["%s=%s" % kv for kv in CREDENTIALS.items()]
    os.execv(sys.executable, [sys.executable, str(WITH_CREDENTIAL)] + pairs + ["--"] + again)


def relogin(argv):
    """Run again with the login read from the vault, for one Uconnect refused. A login given in the
    environment by a long-running caller can have been rotated since that caller started, which the
    per-command vault read used to hide; this gets the current one. Once per command, never a loop."""
    if os.environ.get(RELOGGED) or not WITH_CREDENTIAL.is_file():
        return
    os.environ[RELOGGED] = "1"
    os.environ[WRAPPED] = "1"
    pairs = ["%s=%s" % kv for kv in CREDENTIALS.items()]
    os.execv(sys.executable, [sys.executable, str(WITH_CREDENTIAL)] + pairs
             + ["--", sys.executable, str(Path(__file__).resolve())] + argv)


async def request_live(client, vin, v):
    """Ask the truck to upload a fresh report if it supports that, and wait for the stamps."""
    from py_uconnect import command as C
    from py_uconnect.exceptions import CommandTimeoutError
    cmd = None
    for candidate in (C.COMMAND_DEEP_REFRESH, C.COMMAND_REFRESH_LOCATION):
        if v.supports(candidate):
            cmd = candidate
            break
    if cmd is None:
        return v, False
    before_status, before_info = v.timestamp_status, v.timestamp_info
    try:
        ok = await client.command_verify(vin, cmd, timeout=CONFIRM_S)
    except CommandTimeoutError:
        ok = None
    if ok is False:
        vehicles = await client.refresh()
        return vehicles.get(vin) or v, False
    loop = asyncio.get_running_loop()
    deadline = loop.time() + CONFIRM_S
    while True:
        vehicles = await client.refresh()
        nv = vehicles.get(vin)
        if nv is not None:
            v = nv
            if v.timestamp_status != before_status or v.timestamp_info != before_info:
                return v, True
        if loop.time() + 2 >= deadline:
            return v, False
        await asyncio.sleep(2)


async def raw_notifications(client, vin):
    try:
        return await client.api.get_vehicle_notifications(vin)
    except Exception:
        traceback.print_exc()
        return {}


async def fetch_notifications(client, vin):
    return parse_notifications(await raw_notifications(client, vin))


async def command_verdict(client, vin, cid, action, tries=4, gap=2):
    """True/False from every result Uconnect posted for this command, or None if none yet.
    A success anywhere wins; a start refused because the ignition is on counts as running."""
    seen = None
    for i in range(tries):
        raw = await raw_notifications(client, vin)
        block = (raw or {}).get("notifications") if isinstance(raw, dict) else None
        items = (block or {}).get("items") if isinstance(block, dict) else []
        for n in items or []:
            if not isinstance(n, dict) or n.get("correlationId") != cid:
                continue
            data = ((n.get("notification") or {}).get("data") or {})
            status = str(data.get("status") or "").upper()
            response = str(data.get("response") or "").upper()
            if status == "SUCCESS" or response == "SUCCESS":
                return True
            if action == "start" and "IGNITION_ON" in response:
                return True
            if status in ("FAIL", "FAILED", "FAILURE"):
                seen = False
        if i + 1 < tries:
            await asyncio.sleep(gap)
    return seen


async def run(action):
    import py_uconnect
    from py_uconnect import command as C
    from py_uconnect.exceptions import (AuthenticationError, CommandTimeoutError,
                                        PinAuthenticationError, UconnectError)
    s = os.environ
    brand = py_uconnect.BRANDS.get(s.get("UCONNECT_BRAND") or "RAM_US")
    if brand is None:
        return {"ok": False, "say": "The truck's brand setting is wrong."}
    try:
        async with py_uconnect.Client(s["UCONNECT_EMAIL"], s["UCONNECT_PASSWORD"], s["UCONNECT_PIN"], brand) as client:
            vehicles = await client.refresh()
            if not vehicles:
                return {"ok": False, "say": "Your Ram account has no vehicle on it."}
            vin = s.get("UCONNECT_VIN") or next(iter(vehicles))
            v = vehicles.get(vin)
            if v is None:
                return {"ok": False, "say": "The truck's VIN isn't on your Ram account."}
            if action == "where":
                # Where Ram's service last saw it parked: a read of the cloud, never a command.
                loc = v.location
                if not loc or loc.latitude is None or loc.longitude is None:
                    return {"ok": False, "say": "Ram's service doesn't know where the truck is."}
                return {"ok": True, "say": "", "lat": loc.latitude, "lon": loc.longitude,
                        "at": loc.updated.timestamp() if loc.updated else None}
            if action == "status":
                v, _ = await request_live(client, vin, v)
                events = merge_events(load_local_events(), await fetch_notifications(client, vin))
                inferred = infer_state(v, events, load_briefing_times())
                out = {"ok": True, "say": status_line(v, inferred)}
                out.update(status_fields(v, inferred))
                remember_status(out)
                return out
            name, done, doing = ACTIONS[action]
            cmd = getattr(C, name)
            if not v.supports(cmd):
                return {"ok": False, "say": "Your truck's connected service doesn't offer %s." % doing}
            cid = None
            try:
                cid = await client.command(vin, cmd)
                ok = await client.wait_for_operation(vin, cid, timeout=CONFIRM_S)
            except CommandTimeoutError:
                ok = None
            if ok is not True and cid:
                # Uconnect can post START_SUCCESS then FAILED_IGNITION_ON for one start, and the
                # library reports only the newest, so read the verdict from all of them.
                verdict = await command_verdict(client, vin, cid, action)
                if verdict is not None:
                    ok = verdict
            if ok is None:
                record_event(action, False)
                return {"ok": True, "confirmed": False, "say": "Sent. The truck hasn't confirmed yet."}
            record_event(action, ok)
            return {"ok": ok, "confirmed": ok is True, "say": done if ok else "The truck refused %s." % doing}
    except PinAuthenticationError:
        return {"ok": False, "say": "The Ram app PIN I have is wrong.", "refused_login": True}
    except AuthenticationError:
        return {"ok": False, "say": "The Ram account sign-in failed.", "refused_login": True}
    except UconnectError as e:
        return {"ok": False, "say": "The Ram service didn't answer.", "error": type(e).__name__}


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ACTIONS and action not in ("status", "where"):
        print(json.dumps({"ok": False, "say": "I don't know that truck command."}))
        return 2
    wrap(sys.argv[1:])
    if not configured():
        print(json.dumps({"ok": False, "say": "The truck isn't connected yet."}))
        return 1
    try:
        out = asyncio.run(run(action))
    except Exception as e:  # anything else still has to come back as a sentence
        traceback.print_exc()
        out = {"ok": False, "say": "Something went wrong reaching the truck.", "error": type(e).__name__}
    if out.pop("refused_login", False):
        # Only returns when the login already came from the vault, so there is nothing fresher to try.
        relogin(sys.argv[1:])
    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
