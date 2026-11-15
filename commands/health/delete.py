"""
ARCHDOTS
help: delete a health script
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: script to delete
flags:
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from archdots.ui.console import print_title, title
from archdots.ui.prompts import PromptSession
from archdots.packages.package import get_packages
from archdots.core.exceptions import PackageException
from rich import print
from archdots.core.constants import HEALTH_FOLDER
from pathlib import Path

import shutil

session = PromptSession(auto_yes=bool(args.get("yes")))

all_packages = get_packages(HEALTH_FOLDER)
packages_by_name = {pkg.name: pkg for pkg in all_packages}

if not all_packages:
    print("there are any health scripts to delete")
    exit()

if args["name"]:
    for name in args["name"]:
        if name not in packages_by_name:
            print(f'unknown health script "{name}"')
            exit()
    selected_packages = [packages_by_name[pkg_name] for pkg_name in args["name"]]
else:
    selected_packages = session.checkbox(
        message="Choose health scripts to delete",
        choices=all_packages,
        to_str=lambda pkg: pkg.name,
    )

if not selected_packages or not session.confirm(
    f'are you sure you want to delete {",".join(pkg.name for pkg in selected_packages)}?', default=False
):
    exit()

uninstall_first = False
if any(pkg.check(supress_output=True) for pkg in selected_packages):
    uninstall_first = session.confirm(
        "Do you want to unconfigure the active health scripts before deleting?", default=True
    )

for pkg in selected_packages:
    if uninstall_first and pkg.check(supress_output=True):
        print(f'[red]unconfiguring "{pkg.name}"')
        if not pkg.uninstall():
            raise PackageException(f"Could not unconfigure {pkg.name}")
    print(f'[red]removing "{Path(pkg.pkgbuild).parent}"')
    shutil.rmtree(Path(pkg.pkgbuild).parent)


