import os
import subprocess
from collections.abc import Iterable
from pathlib import Path
from shutil import which

from archdots.ui.console import warn_console
from archdots.ui.progress import progress_decorator
from archdots.packages.managers.base import PackageManager
from archdots.packages.managers.custom import Custom
from archdots.utils.decorators import memoize


_BASE_PRIORITIES = {"required", "important"}
_LIB_SECTIONS = {"libs", "oldlibs", "introspection"}
_EXTENDED_STATES_PATH = Path("/var/lib/apt/extended_states")


def _find_sccs(nodes: Iterable[str], adj: dict[str, set[str]]) -> list[set[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[set[str]] = []

    for start in nodes:
        if start in indices:
            continue
        call_stack: list[tuple[str, list[str], int]] = [(start, list(adj[start]), 0)]
        indices[start] = lowlink[start] = index
        index += 1
        stack.append(start)
        on_stack.add(start)

        while call_stack:
            v, neighbors, ni = call_stack[-1]
            if ni < len(neighbors):
                call_stack[-1] = (v, neighbors, ni + 1)
                w = neighbors[ni]
                if w not in indices:
                    indices[w] = lowlink[w] = index
                    index += 1
                    stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, list(adj[w]), 0))
                elif w in on_stack and indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
                if lowlink[v] == indices[v]:
                    scc: set[str] = set()
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        scc.add(w)
                        if w == v:
                            break
                    sccs.append(scc)

    return sccs


class Apt(PackageManager):
    def __init__(self) -> None:
        super().__init__("apt")

    def get_installed(self, use_memo=False, by_user=True) -> list[str]:
        return self._get_installed_cached(use_memo, by_user)

    def get_auto_installed(self, use_memo: bool = False) -> list[str]:
        return self._get_full_system_data(use_memo)["deps"]

    @memoize
    def _get_installed_cached(self, use_memo: bool, by_user: bool) -> list[str]:
        data = self._get_full_system_data(use_memo)
        return data["user"] if by_user else data["all"]

    def _read_auto_installed(self, architecture: str) -> set[str]:
        if _EXTENDED_STATES_PATH.is_file():
            try:
                auto_pkgs: set[str] = set()
                pkg: str | None = None
                auto: str | None = None
                suffix = f":{architecture}"
                with _EXTENDED_STATES_PATH.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if line.startswith("Package: "):
                            pkg = line[9:].strip().removesuffix(suffix)
                        elif line.startswith("Auto-Installed: "):
                            auto = line[16:].strip()
                        elif line == "\n":
                            if pkg and auto == "1":
                                auto_pkgs.add(pkg)
                            pkg = None
                            auto = None
                    if pkg and auto == "1":
                        auto_pkgs.add(pkg)
                return auto_pkgs
            except OSError:
                pass

        suffix = f":{architecture}"
        return {
            p.removesuffix(suffix)
            for p in self._run_apt("apt-mark showauto")
        }

    @progress_decorator("apt packages")
    @memoize
    def _get_full_system_data(self, use_memo: bool) -> dict[str, list[str]]:
        arch_lines = self._run_apt("dpkg --print-architecture")
        architecture = arch_lines[0] if arch_lines else "amd64"
        arch_suffix = f":{architecture}"

        auto_pkgs = self._read_auto_installed(architecture)

        query_cmd = (
            "dpkg-query -W -f="
            "'${binary:Package}\\t${db:Status-Status}\\t${Essential}\\t${Protected}\\t"
            "${Priority}\\t${Section}\\t${Depends}\\t${Pre-Depends}\\t${Provides}\\n'"
        )
        raw_lines = self._run_apt(query_cmd)

        pkgs: dict[str, tuple[bool, bool, str, str, str, str]] = {}
        provides_map: dict[str, set[str]] = {}

        for line in raw_lines:
            parts = line.split("\t")
            if len(parts) < 9:
                continue
            raw_name, status, essential, protected, priority, section, depends, pre_depends, provides = parts
            if status != "installed":
                continue

            name = raw_name.removesuffix(arch_suffix)
            short_section = section.rsplit("/", 1)[-1] if section else ""
            pkgs[name] = (
                essential == "yes",
                protected == "yes",
                priority,
                short_section,
                depends,
                pre_depends,
            )

            if provides:
                for prov in provides.split(","):
                    prov = prov.strip()
                    if prov:
                        prov_name = prov.split(None, 1)[0].split(":", 1)[0]
                        if prov_name:
                            provides_map.setdefault(prov_name, set()).add(name)

        adj: dict[str, set[str]] = {p: set() for p in pkgs}
        radj: dict[str, set[str]] = {p: set() for p in pkgs}

        for p, (_, _, _, _, depends, pre_depends) in pkgs.items():
            for field in (depends, pre_depends):
                if not field:
                    continue
                for group in field.split(","):
                    group = group.strip()
                    if not group:
                        continue
                    group_installed: set[str] = set()
                    for alt in group.split("|"):
                        alt = alt.strip()
                        if not alt:
                            continue
                        tok = alt.split(None, 1)[0].split(":", 1)[0]
                        if tok in pkgs:
                            group_installed.add(tok)
                        elif tok in provides_map:
                            group_installed.update(provides_map[tok])
                    group_installed.discard(p)
                    if len(group_installed) == 1:
                        dep_target = next(iter(group_installed))
                        adj[p].add(dep_target)
                        radj[dep_target].add(p)

        sccs = _find_sccs(pkgs.keys(), adj)
        has_external_rdep: set[str] = set()
        cycle_secondary_deps: set[str] = set()

        for scc in sccs:
            ext: set[str] = set()
            for v in scc:
                ext |= (radj[v] - scc)
            if ext:
                has_external_rdep |= scc
            elif len(scc) > 1:
                manual_in_scc = sorted(
                    (v for v in scc if v not in auto_pkgs),
                    key=lambda x: (len(x), x),
                )
                if len(manual_in_scc) > 1:
                    cycle_secondary_deps.update(manual_in_scc[1:])

        base_os: set[str] = set()
        lib_pkgs: set[str] = set()
        for p, (is_essential, is_protected, priority, short_section, _, _) in pkgs.items():
            if is_essential or is_protected or priority in _BASE_PRIORITIES:
                base_os.add(p)
            if short_section in _LIB_SECTIONS:
                lib_pkgs.add(p)

        from archdots.config.manager import ConfigManager

        config = ConfigManager().load(use_cache=use_memo)
        pm_pkgs = config.get("pkgs", {})
        configured_apt = {
            p for p in (pm_pkgs.get("apt") or []) if isinstance(p, str)
        } if isinstance(pm_pkgs, dict) else set()

        ignored = self.get_ignored_packages(use_memo=use_memo) - configured_apt
        installed_names = set(pkgs.keys()) - ignored

        raw_deps = ((auto_pkgs & installed_names) | has_external_rdep | cycle_secondary_deps | lib_pkgs) & installed_names
        dep_pkgs = sorted(raw_deps - base_os - configured_apt)
        user_pkgs = sorted((installed_names - raw_deps - base_os) | (configured_apt & installed_names))
        all_pkgs = sorted(pkgs.keys())

        return {
            "all": all_pkgs,
            "user": user_pkgs,
            "deps": dep_pkgs,
        }

    def get_ignored_packages(self, use_memo: bool = False) -> set[str]:
        # 1. Ignore Custom packages (PKGBUILDs)
        custom_names = {pkg.name for pkg in Custom().get_packages(use_memo=use_memo)}

        # 2. Ignore Deb packages defined in config
        from archdots.config.manager import ConfigManager

        config = ConfigManager().load(use_cache=use_memo)
        pm_pkgs = config.get("pkgs", {})
        deb_pkgs = pm_pkgs.get("deb", []) if isinstance(pm_pkgs, dict) else []
        deb_names = {p.split("@", 1)[0] for p in deb_pkgs if isinstance(p, str)}

        return custom_names | deb_names

    def _run_apt(self, command: str) -> list[str]:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=True,
            text=True,
        )
        stdout_data, _ = process.communicate()
        if process.returncode != 0:
            return []
        return [line.rstrip("\r\n") for line in stdout_data.splitlines() if line.strip()]

    def install(self, packages: list[str], force=True) -> bool:
        if not packages:
            return True
        process = subprocess.Popen(
            f"sudo apt-get install -y {' '.join(packages)}", shell=True
        )
        process.communicate()
        return process.returncode == 0

    def _simulate_extra_removals(self, packages: list[str]) -> list[str]:
        try:
            env = {**os.environ, "LC_ALL": "C"}
            result = subprocess.run(
                ["apt-get", "-s", "remove", *packages],
                capture_output=True,
                text=True,
                env=env,
            )
            if result.returncode != 0:
                return []
            requested = set(packages)
            removed: set[str] = set()
            for line in result.stdout.splitlines():
                if line.startswith("Remv "):
                    parts = line.split()
                    if len(parts) >= 2:
                        removed.add(parts[1].split(":", 1)[0])
            return sorted(removed - requested)
        except OSError:
            return []

    def uninstall(self, packages: list[str]) -> bool:
        if not packages:
            return True
        extra_removals = self._simulate_extra_removals(packages)
        if extra_removals:
            warn_console.print(
                "warning: apt also needs to remove reverse-dependent packages: "
                + ", ".join(extra_removals)
            )
            cmd = f"sudo apt-get remove {' '.join(packages)}"
        else:
            cmd = f"sudo apt-get remove -y {' '.join(packages)}"
        process = subprocess.Popen(cmd, shell=True)
        process.communicate()
        return process.returncode == 0

    def is_available(self) -> bool:
        return which("apt-get") is not None
