"""
ARCHDOTS
help: start the dots-tray daemon
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from archdots.tray.manager import start_tray

sys.exit(start_tray())
