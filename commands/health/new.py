"""
ARCHDOTS
help: create a new health script
arguments:
  - name: name
    required: false
    type: str
    help: script name
  - name: description
    required: false
    type: str
    help: script description
flags:
  - long: --platform
    type: str
    help: platform for the health script
  - long: --depends
    type: str
    nargs: +
    help: dependencies (e.g. apt:curl custom:foo)
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
  - long: --managed
    type: bool
    help: add health script as managed in config.yaml
  - long: --no-edit
    type: bool
    help: do not open PKGBUILD in editor
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import os
import sys
from pathlib import Path

from rich import print
from archdots.ui.console import print_title
from archdots.ui.prompts import PromptSession
from archdots.packages.package import Package
from archdots.packages.dependencies import are_custom_packages_valid
from archdots.packages.managers import Custom, Health
from archdots.packages.managers.registry import get_package_managers
from archdots.utils.editors import default_editor
from archdots.utils.templates import generate_pkgbuild_template
from archdots.core.constants import HEALTH_FOLDER, PLATFORM
from archdots.core.platforms.registry import get_current_platform, get_all_platforms

session = PromptSession(auto_yes=bool(args.get("yes")))

current_platform = get_current_platform()
supported_platforms = [
    p.name for p in get_all_platforms() if current_platform.supports(p.name)
]

if args.get("platform"):
    selected_platform = args["platform"]
else:
    selected_platform = session.choose(
        message="Choose platform for new health script",
        choices=supported_platforms,
        default=current_platform.name,
    )
    if not selected_platform:
        sys.exit(0)

valid_platforms = [p.name for p in get_all_platforms()]
if any(
    Path(HEALTH_FOLDER).joinpath(d).is_dir()
    for d in valid_platforms
    if Path(HEALTH_FOLDER).exists()
):
    effective_health_folder = Path(HEALTH_FOLDER) / selected_platform
else:
    effective_health_folder = Path(HEALTH_FOLDER)

os.makedirs(effective_health_folder, exist_ok=True)

if not args.get("name") or not args.get("description"):
    print_title(
        "fill in all health script informations. Fields suffixed with [red](*)[/] are mandatory"
    )

if args.get("name"):
    pkg_name = args["name"].casefold().replace(" ", "_")
else:
    while not (pkg_name := session.ask("name [red](*)", required=True)):
        pass
    pkg_name = pkg_name.casefold().replace(" ", "_")

if args.get("description"):
    pkg_description = args["description"]
else:
    while not (pkg_description := session.ask("description [red](*)", required=True)):
        pass

all_packages = Custom().get_packages()
all_health = Health().get_packages()
package_managers = get_package_managers()

pkg_url = ""
pkg_sources = []

if args.get("depends") is not None:
    pkg_dependencies = args["depends"]
    new_pkg = Package(
        pkg_name,
        pkg_description,
        pkg_url,
        pkg_dependencies,
        pkg_sources,
        str(effective_health_folder / pkg_name / "PKGBUILD"),
        ["check", "install", "uninstall"],
        platform=selected_platform,
        kind="health",
    )
    are_custom_packages_valid(all_packages, all_health_packages=[*all_health, new_pkg])
else:
    print_title("Dependencies")
    print(
        'dependencies are structured like "packagemanager:name". Ex:  apt:ping, custom:package, health:rustup'
    )
    print(
        "available package managers: "
        + ", ".join(f"[cyan]{pm.name}[/]" for pm in package_managers)
    )
    print(
        "available custom dependencies: "
        + ", ".join(f"[cyan]{pkg.name}[/]" for pkg in all_packages)
    )
    if all_health:
        print(
            "available health dependencies: "
            + ", ".join(f"[cyan]health:{pkg.name}[/]" for pkg in all_health)
        )
    print("\nleave empty for no dependencies")

    while True:
        deps_input = session.ask("dependencies (comma-separated)")
        pkg_dependencies = [d.strip() for d in deps_input.split(",") if d.strip()] if deps_input else []
        new_pkg = Package(
            pkg_name,
            pkg_description,
            pkg_url,
            pkg_dependencies,
            pkg_sources,
            str(effective_health_folder / pkg_name / "PKGBUILD"),
            ["check", "install", "uninstall"],
            platform=selected_platform,
            kind="health",
        )
        try:
            are_custom_packages_valid(all_packages, all_health_packages=[*all_health, new_pkg])
            break
        except Exception as e:
            print(f"[red]Error:[/] {e}")

new_pkgbuild = generate_pkgbuild_template(
    pkg_name=pkg_name,
    pkg_description=pkg_description,
    pkg_dependencies=pkg_dependencies,
    platform=selected_platform,
    is_health_script=True,
)

os.makedirs(effective_health_folder / pkg_name, exist_ok=True)
with open(effective_health_folder / pkg_name / "PKGBUILD", "w") as f:
    f.write(new_pkgbuild + "\n")

should_add = args.get("managed") or (
    not args.get("managed")
    and session.confirm(f"Add {pkg_name} as a managed health script?", default=True)
)
if should_add:
    from archdots.config.manager import ConfigManager

    config = ConfigManager().load()
    if "health" not in config or not isinstance(config["health"], list):
        config["health"] = []
    if pkg_name not in config["health"]:
        config["health"].append(pkg_name)
    ConfigManager().save(config)

if not args.get("no_edit") and not bool(args.get("yes")):
    if session.confirm("Open PKGBUILD on default EDITOR?", default=True):
        default_editor(effective_health_folder / pkg_name / "PKGBUILD")


