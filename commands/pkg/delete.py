"""
ARCHDOTS
help: delete a custom package
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: package to delete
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
from archdots.core.exceptions import PackageException
from archdots.packages.managers import Custom
from rich import print
from archdots.core.constants import CONFIG_FOLDER
from pathlib import Path

import shutil

from archdots.config.manager import ConfigManager

PACKAGES_PATH = Path(CONFIG_FOLDER) / "packages"

session = PromptSession(auto_yes=bool(args.get("yes")))

all_packages = Custom().get_packages()
packages_by_name = {pkg.name: pkg for pkg in all_packages}

if not all_packages:
    print("there are any packages delete")
    exit()

if args["name"]:
    for name in args["name"]:
        if name not in packages_by_name:
            print(f'unknown package "{name}"')
            exit()
    selected_packages = [packages_by_name[pkg_name] for pkg_name in args["name"]]
else:
    selected_packages = session.checkbox(
        message="Choose packages to delete",
        choices=all_packages,
        to_str=lambda pkg: pkg.name,
    )

if not selected_packages or not session.confirm(
    f'are you sure you want to delete {",".join(pkg.name for pkg in selected_packages)}?', default=False
):
    exit()

settings = ConfigManager().load()

for pkg in selected_packages:
    if pkg.check(supress_output=True):
        print(f'[red]uninstalling "{pkg.name}"')
        if not pkg.uninstall():
            raise PackageException(f"Could not uninstall {pkg.name}")
    print(f'[red]removing "{Path(pkg.pkgbuild).parent}"')
    shutil.rmtree(Path(pkg.pkgbuild).parent)
    for section in ("pkgs", "pkg"):
        if (
            section in settings
            and isinstance(settings[section], dict)
            and "custom" in settings[section]
            and isinstance(settings[section]["custom"], list)
            and pkg.name in settings[section]["custom"]
        ):
            while pkg.name in settings[section]["custom"]:
                settings[section]["custom"].remove(pkg.name)

ConfigManager().save(settings)


