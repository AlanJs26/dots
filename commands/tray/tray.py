"""
ARCHDOTS
help: manage the optional dots-tray system tray daemon
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from archdots.tray.manager import print_tray_status

sys.exit(print_tray_status())
