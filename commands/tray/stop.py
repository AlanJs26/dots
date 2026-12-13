"""
ARCHDOTS
help: stop the dots-tray daemon
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from archdots.tray.manager import stop_tray

sys.exit(stop_tray())
