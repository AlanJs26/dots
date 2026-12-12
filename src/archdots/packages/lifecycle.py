import os
import subprocess
from pathlib import Path
from shutil import which

from archdots.ui.console import print_title, warn_console
from archdots.core.exceptions import PackageException
from archdots.core.platforms.registry import get_current_platform
from archdots.packages.parser import classify_pkgbuild_symbols
from archdots.utils.path_utils import refresh_session_path

_WARNED_PKGBUILD_SYMBOLS: set[tuple[str, str]] = set()


def _format_bash_scalar(value) -> str:
    from archdots.package_parser import QuotedStr

    if value is None:
        return "''"
    if isinstance(value, QuotedStr):
        if value.quote == "'":
            escaped = str(value).replace("'", "'\\''")
            return f"'{escaped}'"
        return f'"{value}"'
    return f'"{value}"'


def _format_bash_custom_vars(custom_vars: list[tuple[str, object]]) -> str:
    lines: list[str] = []
    for key, value in custom_vars:
        if isinstance(value, list):
            items = " ".join(_format_bash_scalar(item) for item in value)
            lines.append(f"{key}=({items})")
        else:
            lines.append(f"{key}={_format_bash_scalar(value)}")
    return "\n".join(lines)


def _format_bash_custom_funcs(custom_funcs) -> str:
    blocks: list[str] = []
    for func in custom_funcs:
        if func.name.endswith("_powershell"):
            continue
        body = func.content.replace("\r\n", "\n")
        blocks.append(f"{func.name}() {{\n{body}\n}}")
    return "\n\n".join(blocks)


def _format_ps_scalar(value) -> str:
    from archdots.package_parser import QuotedStr

    if value is None:
        return "''"
    if isinstance(value, QuotedStr):
        if value.quote == "'":
            escaped = str(value).replace("'", "''")
            return f"'{escaped}'"
        return f'"{value}"'
    if str(value) in ("true", "false"):
        return f"${value}"
    return f'"{value}"'


def _format_ps_custom_vars(custom_vars: list[tuple[str, object]]) -> str:
    lines: list[str] = []
    for key, value in custom_vars:
        if isinstance(value, list):
            items = ", ".join(_format_ps_scalar(item) for item in value)
            lines.append(f"${key} = @({items})")
        else:
            lines.append(f"${key} = {_format_ps_scalar(value)}")
    return "\n".join(lines)


def _format_ps_custom_funcs(custom_funcs) -> str:
    blocks: list[str] = []
    for func in custom_funcs:
        if not func.name.endswith("_powershell"):
            continue
        ps_name = func.name.removesuffix("_powershell")
        blocks.append(f"function {ps_name} {{\n{func.content}\n}}")
    return "\n\n".join(blocks)


def _warn_unknown_symbols(package, unknown_vars: list[str], unknown_funcs: list[str]) -> None:
    pkg_key = str(package.pkgbuild)
    for var_name in unknown_vars:
        sym_key = (pkg_key, f"var:{var_name}")
        if sym_key not in _WARNED_PKGBUILD_SYMBOLS:
            _WARNED_PKGBUILD_SYMBOLS.add(sym_key)
            warn_console.print(
                f"warning: [{package.name}] ignoring unexpected variable '{var_name}' "
                "(custom variables must start with '_')"
            )
    for func_name in unknown_funcs:
        sym_key = (pkg_key, f"func:{func_name}")
        if sym_key not in _WARNED_PKGBUILD_SYMBOLS:
            _WARNED_PKGBUILD_SYMBOLS.add(sym_key)
            warn_console.print(
                f"warning: [{package.name}] ignoring unexpected function '{func_name}()' "
                "(custom functions must start with '_')"
            )

current_platform = get_current_platform()

if current_platform.supports("windows"):
    _git_sh = (
        Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        / "Git"
        / "bin"
        / "sh.exe"
    )
    if _git_sh.exists():
        BASH_CMD = f'"{_git_sh}"'
    else:
        _bash = which("bash") or which("sh")
        if _bash:
            BASH_CMD = f'"{_bash}"'
        else:
            warn_console.print(
                "No valid bash/sh shell found (looked in Program Files/Git/bin and PATH). Execution may fail."
            )
            BASH_CMD = "sh"
else:
    BASH_CMD = "bash"


def run_pkgbuild_function(
    package, name: str, supress_output=False, sources: list[str] | None = None
) -> int:
    """Execute one function from a package PKGBUILD script."""
    refresh_session_path()
    sources = sources or []
    os.makedirs(package.get_cache_folder(), exist_ok=True)
    sudo = "gsudo" if get_current_platform().supports("windows") else "sudo"

    from archdots.package_parser import parse_from_path

    parsed_items, parsed_functions = parse_from_path(package.pkgbuild)
    custom_vars, custom_funcs, unknown_vars, unknown_funcs = classify_pkgbuild_symbols(
        parsed_items, parsed_functions
    )
    _warn_unknown_symbols(package, unknown_vars, unknown_funcs)

    found_function = next(
        filter(
            lambda func: func.name in (name, f"{name}_powershell"), parsed_functions
        ),
        None,
    )
    if not found_function:
        raise PackageException(
            f'tried to executed an unknown PKGBUILD function "{name}"',
            package,
        )

    is_check_function = name.startswith("check")

    if found_function.name.endswith("_powershell"):
        hashtable = ""
        if sources:
            hashtable = "$sourced = @{\n"
            for i, folder in enumerate(sources):
                hashtable += f'"{i}" = "{folder}"\n'
            hashtable += "}"

        ps_custom_vars = _format_ps_custom_vars(custom_vars)
        ps_custom_funcs = _format_ps_custom_funcs(custom_funcs)
        ps_extras = "\n".join(part for part in (ps_custom_vars, ps_custom_funcs) if part)

        file_command_path = Path(package.get_cache_folder()) / f"{name}.ps1"
        with open(file_command_path, "w", encoding="utf-8") as f:
            f.write(
                '$ErrorActionPreference = "Stop"\n'
                + r"""
                   function Uninstall-Program {Param([string]$name)
                   $uninstall32 = gci "HKLM:\SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall" | foreach { gp $_.PSPath } | ? { $_ -match $name } | select UninstallString
                   $uninstall64 = gci "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" | foreach { gp $_.PSPath } | ? { $_ -match $name } | select UninstallString

                   if ($uninstall64) {
                   $uninstall64 = $uninstall64.UninstallString -Replace "msiexec.exe","" -Replace "/I","" -Replace "/X",""
                   $uninstall64 = $uninstall64.Trim()
                   Write "Uninstalling..."
                   start-process "msiexec.exe" -arg "/X $uninstall64 /qb" -Wait}
                   if ($uninstall32) {
                   $uninstall32 = $uninstall32.UninstallString -Replace "msiexec.exe","" -Replace "/I","" -Replace "/X",""
                   $uninstall32 = $uninstall32.Trim()
                   Write "Uninstalling..."
                   start-process "msiexec.exe" -arg "/X $uninstall32 /qb" -Wait}
                   }
                   """
                + "function which {Param([string]$command) if ((Get-Command $command -ErrorAction SilentlyContinue) -eq $null) {exit 1}}"
                + '$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")\n'
                + f'$PKGPATH = "{os.path.dirname(package.pkgbuild)}"\n{hashtable}\n{ps_extras}\n{found_function.content}'
            )

        powershell_cmd = which("pwsh") or which("powershell")
        if not powershell_cmd:
            warn_console.print(
                "PowerShell (pwsh or powershell) not found. Execution may fail."
            )
            powershell_cmd = "pwsh"
        command = f"{sudo if package.elevated and not is_check_function else ''} \"{powershell_cmd}\" -ExecutionPolicy ByPass -File \"{file_command_path.resolve()}\"".strip()

        process = subprocess.Popen(
            command,
            shell=True,
            executable=None,
            stdout=subprocess.DEVNULL if supress_output else None,
            stderr=subprocess.DEVNULL if supress_output else None,
            cwd=package.get_cache_folder(),
        )
    else:
        bashdict = ""
        if sources:
            for i, folder in enumerate(sources):
                bashdict += f'["{i}"]="{folder}" '
            bashdict = "declare -A sourced=(" + bashdict.strip() + ")"

        bash_custom_vars = _format_bash_custom_vars(custom_vars)
        bash_custom_funcs = _format_bash_custom_funcs(custom_funcs)
        bash_header_parts = [
            f'PKGPATH="{os.path.dirname(package.pkgbuild).replace(os.sep, "/")}"',
            bashdict,
            bash_custom_vars,
            bash_custom_funcs,
        ]
        bash_header = "\n".join(part for part in bash_header_parts if part)

        file_command_path = Path(package.get_cache_folder()) / f"{name}.sh"
        with open(file_command_path, "w", encoding="utf-8") as f:
            # We fix line endings avoiding windows \r\n issues on bash
            content = found_function.content.replace("\r\n", "\n")
            f.write(f"{bash_header}\n\n{content}\n")

        command = f"{sudo if package.elevated and not is_check_function else ''} {BASH_CMD} \"{file_command_path.resolve()}\"".strip()

        process = subprocess.Popen(
            command,
            shell=True,
            executable=None,
            stdout=subprocess.DEVNULL if supress_output else None,
            stderr=subprocess.DEVNULL if supress_output else None,
            cwd=package.get_cache_folder(),
        )

    process.communicate()
    refresh_session_path()
    return int(process.returncode)


def check(package, supress_output=False):
    if not supress_output:
        print_title("Checking")

    if package.source_on_check:
        sources = package.fetch_sources()
        os.makedirs(package.get_cache_folder(), exist_ok=True)
        with open(
            Path(package.get_cache_folder()) / "sources.txt", "w", encoding="utf-8"
        ) as f:
            f.writelines(sources)
    else:
        sources = []

    return run_pkgbuild_function(package, "check", supress_output, sources) == 0


def check_updates(package, supress_output=False) -> bool:
    if "check_updates" not in package.available_functions:
        return False

    if not supress_output:
        print_title(f"Checking updates for [cyan]{package.name}")

    if package.source_on_check:
        sources = package.fetch_sources()
        os.makedirs(package.get_cache_folder(), exist_ok=True)
        with open(
            Path(package.get_cache_folder()) / "sources.txt", "w", encoding="utf-8"
        ) as f:
            f.writelines(sources)
    else:
        sources = []

    return run_pkgbuild_function(package, "check_updates", supress_output, sources) == 0


def update(package, supress_output=False, force=False):
    if not package.check(supress_output=True):
        return install(package, supress_output=supress_output, force=True)

    if not supress_output:
        print_title(f"Updating [cyan]{package.name}")

    if not force and "check_updates" in package.available_functions:
        if not check_updates(package, supress_output=True):
            print_title(f"{package.name} is already up to date", color="yellow")
            return True

    sources = package.fetch_sources()
    os.makedirs(package.get_cache_folder(), exist_ok=True)
    with open(
        Path(package.get_cache_folder()) / "sources.txt", "w", encoding="utf-8"
    ) as f:
        f.writelines(sources)

    target_fn = "update" if "update" in package.available_functions else "install"
    status = run_pkgbuild_function(package, target_fn, supress_output, sources) == 0
    if status:
        print_title(f"Successfully updated [cyan]{package.name}", color="green")
    return status


def install(package, supress_output=False, force=False):
    is_installed = package.check(supress_output)
    if is_installed:
        if not force:
            print_title(f"{package.name} Already installed", color="yellow")
            return True
        if "update" in package.available_functions:
            return update(package, supress_output=supress_output, force=True)

    if not supress_output:
        print_title(f"Installing [cyan]{package.name}")

    sources = package.fetch_sources()
    os.makedirs(package.get_cache_folder(), exist_ok=True)
    with open(
        Path(package.get_cache_folder()) / "sources.txt", "w", encoding="utf-8"
    ) as f:
        f.writelines(sources)

    status = run_pkgbuild_function(package, "install", supress_output, sources) == 0
    if status:
        print_title(f"Successfully installed [cyan]{package.name}", color="green")
    return status


def uninstall(package, supress_output=False, force=False):
    if not supress_output:
        print_title(f"Uninstalling [cyan]{package.name}")

    if not force and not package.check(supress_output):
        print_title(f"{package.name} is not installed. Cannot uninstall", color="red")
        return False

    sources_txt = Path(package.get_cache_folder()) / "sources.txt"
    sources: list[str] = []
    if os.path.isfile(sources_txt):
        with open(sources_txt, "r", encoding="utf-8") as f:
            sources = [line.strip() for line in f.readlines()]

    status = run_pkgbuild_function(package, "uninstall", supress_output, sources) == 0
    if status:
        print_title(f"Successfully uninstalled [cyan]{package.name}", color="green")
    return status
