"""
ARCHDOTS
help: show dots-tray installation and daemon status
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from archdots.tray.manager import print_tray_status

sys.exit(print_tray_status())
