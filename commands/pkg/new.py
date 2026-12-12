"""
ARCHDOTS
help: create a new custom package
arguments:
  - name: name
    required: false
    type: str
    help: package name
  - name: description
    required: false
    type: str
    help: package description
flags:
  - long: --url
    type: str
    help: package url
  - long: --platform
    type: str
    help: platform for the package
  - long: --depends
    type: str
    nargs: +
    help: package dependencies (e.g. apt:curl custom:foo)
  - long: --sources
    type: str
    nargs: +
    help: package source URLs
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
  - long: --managed
    type: bool
    help: add package as managed in config.yaml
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
from urllib.parse import urlparse

from rich import print
from archdots.ui.console import print_title
from archdots.ui.prompts import PromptSession
from archdots.packages.package import Package
from archdots.packages.dependencies import are_custom_packages_valid
from archdots.packages.managers import Custom, Health
from archdots.packages.managers.registry import get_package_managers
from archdots.utils.editors import default_editor
from archdots.utils.templates import generate_pkgbuild_template
from archdots.core.constants import PACKAGES_FOLDER, PLATFORM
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
        message="Choose platform for new package",
        choices=supported_platforms,
        default=current_platform.name,
    )
    if not selected_platform:
        sys.exit(0)

valid_platforms = [p.name for p in get_all_platforms()]
if any(
    Path(PACKAGES_FOLDER).joinpath(d).is_dir()
    for d in valid_platforms
    if Path(PACKAGES_FOLDER).exists()
):
    effective_packages_folder = Path(PACKAGES_FOLDER) / selected_platform
else:
    effective_packages_folder = Path(PACKAGES_FOLDER)

os.makedirs(effective_packages_folder, exist_ok=True)

if not args.get("name") or not args.get("description") or not args.get("url"):
    print_title(
        "fill in all package informations. Fields suffixed with [red](*)[/] are mandatory"
    )

if args.get("name"):
    pkg_name = args["name"].casefold().replace(" ", "_")
else:
    while not (pkg_name := session.ask("package name [red](*)", required=True)):
        pass
    pkg_name = pkg_name.casefold().replace(" ", "_")

if args.get("description"):
    pkg_description = args["description"]
else:
    while not (pkg_description := session.ask("package description [red](*)", required=True)):
        pass

if args.get("url"):
    pkg_url = args["url"]
else:
    while True:
        pkg_url = session.ask("package url (where to find it) [red](*)", required=True)
        if not pkg_url:
            continue
        parsed_url = urlparse(pkg_url)
        if parsed_url.scheme in ("http", "https") and parsed_url.netloc:
            break
        print("[red]Error:[/] invalid URL format (expected http:// or https://)")

if args.get("sources") is not None:
    pkg_sources = args["sources"]
else:
    first_source = session.ask("package source (downloadable resource)")
    pkg_sources = list(filter(str, [first_source])) if first_source else []
    while pkg_sources and session.confirm("there are any additional sources?", default=False):
        additional_source = session.ask("package source (downloadable resource)")
        if additional_source:
            pkg_sources.append(additional_source)

all_packages = Custom().get_packages()
all_health = Health().get_packages()
package_managers = get_package_managers()

if args.get("depends") is not None:
    pkg_dependencies = args["depends"]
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
            str(effective_packages_folder / pkg_name / "PKGBUILD"),
            ["check", "install", "uninstall"],
            platform=selected_platform,
        )
        try:
            are_custom_packages_valid([*all_packages, new_pkg], all_health_packages=all_health)
            break
        except Exception as e:
            print(f"[red]Error:[/] {e}")
else:
    new_pkg = Package(
        pkg_name,
        pkg_description,
        pkg_url,
        pkg_dependencies,
        pkg_sources,
        str(effective_packages_folder / pkg_name / "PKGBUILD"),
        ["check", "install", "uninstall"],
        platform=selected_platform,
    )
    are_custom_packages_valid([*all_packages, new_pkg], all_health_packages=all_health)

new_pkgbuild = generate_pkgbuild_template(
    pkg_name=pkg_name,
    pkg_description=pkg_description,
    pkg_dependencies=pkg_dependencies,
    platform=selected_platform,
    pkg_url=pkg_url,
    pkg_sources=pkg_sources,
    is_health_script=False,
)

os.makedirs(effective_packages_folder / pkg_name, exist_ok=True)
with open(effective_packages_folder / pkg_name / "PKGBUILD", "w") as f:
    f.write(new_pkgbuild + "\n")

should_add = args.get("managed") or (
    not args.get("managed") and session.confirm(f"Add {pkg_name} as a managed package?", default=True)
)
if should_add:
    from archdots.config.manager import ConfigManager

    config = ConfigManager().load()
    if "pkgs" not in config:
        config["pkgs"] = {}
    if "custom" not in config["pkgs"]:
        config["pkgs"]["custom"] = []
    if pkg_name not in config["pkgs"]["custom"]:
        config["pkgs"]["custom"].append(pkg_name)
    ConfigManager().save(config)

if not args.get("no_edit") and not bool(args.get("yes")):
    if session.confirm("Open PKGBUILD on default EDITOR?", default=True):
        default_editor(effective_packages_folder / pkg_name / "PKGBUILD")


