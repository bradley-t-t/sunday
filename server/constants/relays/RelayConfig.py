"""Where the relay runs, as the profile names it."""
from constants.profiles import OwnerConfig as owner_config

HOST = owner_config.get("host.ssh", "")   # how the Mac reaches this host over ssh
