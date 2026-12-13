"""
ARCHDOTS
help: restart the dots-tray daemon
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from archdots.tray.manager import restart_tray

sys.exit(restart_tray())
