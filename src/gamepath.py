"""Where Star Citizen is installed: in the LUG Helper's Wine prefix, or the one VQ_WINEPREFIX names."""
import os

PREFIX = os.environ.get("VQ_WINEPREFIX") or os.path.expanduser("~/Games/star-citizen")
ROOT = os.path.join(PREFIX, "drive_c", "Program Files", "Roberts Space Industries", "StarCitizen")     # a folder in it for each channel
LIVE = os.path.join(ROOT, "LIVE")
