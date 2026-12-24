"""Truck commands, read and run without a model."""

import asyncio
import json
import sys
from pathlib import Path

from constants.voices.VoiceConfig import log
from utils.environments.EnvironmentUtility import env_str

# The truck (phone/ in this repo, run from ~/sunday-phone): its commands and its status.
SUNDAY_CAR = Path(env_str("VOICE_SUNDAY_CAR", str(Path.home() / "sunday-phone")))
_car = None


def truck_intent(heard: str) -> str:
    """The truck command in what the speaker said ("start", "lock", "status" ...), or "": the
    gateway's own reading (sunday-phone/CarGateway.py), so the phone and the house agree."""
    global _car
    if _car is None:
        _car = False
        try:
            import importlib.util
            # CarGateway.py imports its neighbours (briefing, truck) by name, so its folder
            # has to be on the path or the import fails and every truck question goes to a model.
            if str(SUNDAY_CAR) not in sys.path:
                sys.path.append(str(SUNDAY_CAR))
            gateway = SUNDAY_CAR / "CarGateway.py"
            # Fallback for a Pi whose car folder hasn't been deployed yet; remove after the next release.
            if not gateway.exists():
                gateway = SUNDAY_CAR / "car_gateway.py"
            spec = importlib.util.spec_from_file_location("CarGateway", gateway)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _car = mod
        except (ImportError, OSError, SyntaxError) as e:
            log.warning("truck: CarGateway.py could not be loaded, so truck questions go to a model: %s: %s",
                        type(e).__name__, e)
        except Exception:
            log.exception("truck: CarGateway.py could not be loaded, so truck questions go to a model")
    return _car.truck_intent(heard) if _car else ""


async def run_truck(action: str) -> str:
    """TruckService.py's sentence for one action. It signs in with the vault's login itself."""
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(SUNDAY_CAR / "services" / "trucks" / "TruckService.py"), action,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 60)
        if err.strip():
            log.warning("truck: %s wrote to stderr: %s", action, err.decode(errors="replace").strip()[-2000:])
        said = json.loads(out.decode().strip().splitlines()[-1]).get("say", "")
    except (OSError, asyncio.TimeoutError, ValueError, IndexError) as e:
        log.warning("truck: %s failed: %s", action, f"{type(e).__name__}: {e}"[:200])
        said = ""
    except Exception:
        log.exception("truck: %s failed", action)
        said = ""
    log.info("truck: %s -> %r", action, said)
    return said or "I couldn't reach the truck."
