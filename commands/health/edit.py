"""
ARCHDOTS
help: open a health script in default editor
arguments:
  - name: name
    required: false
    type: str
    help: script to edit
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from archdots.ui.console import print_title
from archdots.ui.prompts import PromptSession
from archdots.utils import default_editor
from rich import print
from archdots.core.constants import HEALTH_FOLDER
from archdots.packages.package import get_packages

all_packages = get_packages(HEALTH_FOLDER)
packages_by_name = {pkg.name: pkg for pkg in all_packages}

if name := args["name"]:
    if name not in packages_by_name:
        print(f'unknown health script "{name}"')
        exit()
    selected_package = packages_by_name[name]
else:
    session = PromptSession()
    selected_package = session.choose(
        message="Choose which heath script to edit",
        choices=all_packages,
        to_str=lambda pkg: pkg.name,
    )
    if not selected_package:
        exit()

default_editor(selected_package.pkgbuild)


