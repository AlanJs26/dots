"""
ARCHDOTS
help: open a custom package in default editor
arguments:
  - name: name
    required: false
    type: str
    help: package to edit
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print
from archdots.ui.console import print_title
from archdots.ui.prompts import PromptSession
from archdots.utils.editors import default_editor
from archdots.packages.managers import Custom

all_packages = Custom().get_packages()
packages_by_name = {pkg.name: pkg for pkg in all_packages}

name = args["name"]
if name:
    if name not in packages_by_name:
        print(f'unknown package "{name}"')
        exit()
    selected_package = packages_by_name[name]
else:
    session = PromptSession()
    selected_package = session.choose(
        message="Choose which package to edit",
        choices=all_packages,
        to_str=lambda pkg: pkg.name,
    )
    if not selected_package:
        exit()


default_editor(selected_package.pkgbuild)


