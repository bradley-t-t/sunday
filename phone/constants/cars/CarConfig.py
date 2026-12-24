"""Where the car gateway's files are, and the times its modules share. phone/ deploys to ~/sunday-phone as a
directory of its own, so it shares nothing with server/."""
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
HERE = Path(__file__).resolve().parents[2]
CT = ZoneInfo("America/Chicago")
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))   # server/services/pictures/LivePictureService.py reads it too
BRIEFING_FILE = STATE / "briefing.json"       # BriefingService.py's arm, play and words
TRUCK_STATUS = STATE / "truck-status.json"     # TruckService.py's last successful status read
TRUCK_EVENTS = STATE / "truck-events.json"     # the commands TruckService.py sent, and how each went
LOG = HERE / "car-gateway.log"
VOICE = "http://127.0.0.1:8794"
VOICE_DATA = HOME / "voice-assistant" / "data"
TRUCK = [sys.executable, str(HERE / "services" / "trucks" / "TruckService.py")]   # it finds its own venv, and its
# own login unless the caller already holds one in its environment, which saves it a vault read per command

REMOTE_START_S = 15 * 60    # a confirmed Ram remote start runs this long, then shuts off unless driven
DRIVE_RECENT_S = 5 * 60     # a briefing play (Driving Focus) this recent means the truck is still being driven
