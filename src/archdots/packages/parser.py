import os
from pathlib import Path
from typing import Any

from archdots.core.exceptions import PackageException

KNOWN_REQUIRED_FIELDS = {"depends", "description", "source", "url"}
KNOWN_OPTIONAL_FIELDS = {
    "installed_dependencies",
    "inverse_depends",
    "platform",
    "source_on_check",
    "elevated",
}
KNOWN_REQUIRED_FUNCS = {"check", "install", "uninstall"}
KNOWN_OPTIONAL_FUNCS = {"update", "check_updates"}
KNOWN_ALL_FUNCS = KNOWN_REQUIRED_FUNCS | KNOWN_OPTIONAL_FUNCS
_DEP_VARIANT_SUFFIXES = ("_installed_dependencies", "_inverse_depends", "_depends")


def is_known_field(key: str) -> bool:
    """Return True if key is an official PKGBUILD variable or valid platform variant."""
    if key in KNOWN_REQUIRED_FIELDS or key in KNOWN_OPTIONAL_FIELDS:
        return True
    for suffix in _DEP_VARIANT_SUFFIXES:
        if key.endswith(suffix):
            plat_name = key.removesuffix(suffix)
            from archdots.core.platforms.registry import get_platform_by_name

            return get_platform_by_name(plat_name) is not None
    return False


def classify_pkgbuild_symbols(items, funcs):
    """Split PKGBUILD items and functions into custom (_-prefixed) and unknown symbols."""
    custom_vars: list[tuple[str, Any]] = []
    custom_funcs = []
    unknown_vars: list[str] = []
    unknown_funcs: list[str] = []

    for item in items:
        if item.key.startswith("_"):
            custom_vars.append((item.key, item.value))
        elif not is_known_field(item.key):
            unknown_vars.append(item.key)

    for func in funcs:
        if func.name.startswith("_"):
            custom_funcs.append(func)
        elif func.name.removesuffix("_powershell") not in KNOWN_ALL_FUNCS:
            unknown_funcs.append(func.name)

    return custom_vars, custom_funcs, unknown_vars, unknown_funcs


def _to_plain_value(val: Any) -> Any:
    if isinstance(val, list):
        return [str(v) for v in val]
    if isinstance(val, str):
        return str(val)
    return val


def parse_package_lark(pkgbuild_path: str | Path) -> tuple[dict[str, Any], list[str]]:
    from archdots.package_parser import parse_from_path

    items, funcs = parse_from_path(pkgbuild_path)

    fields_dict = {item.key: _to_plain_value(item.value) for item in items}
    func_names = [func.name for func in funcs]

    return fields_dict, func_names


def package_from_path(folder_path: str | Path, package_cls, kind: str = "custom"):
    folder_path = Path(folder_path)
    pkg_name = folder_path.stem
    pkgbuild_path = folder_path / "PKGBUILD"

    fields_dict, funcs = parse_package_lark(pkgbuild_path)

    # Merge platform-specific dependency lists
    from archdots.core.platforms.registry import get_current_platform

    current_platform = get_current_platform()

    dep_fields = ("installed_dependencies", "inverse_depends", "depends")
    for base_field in dep_fields:
        suffix = f"_{base_field}"
        for key in list(fields_dict.keys()):
            if key in dep_fields or not key.endswith(suffix):
                continue
            if base_field == "depends" and (
                key.endswith("_inverse_depends")
                or key.endswith("_installed_dependencies")
            ):
                continue
            plat_name = key.removesuffix(suffix)
            if current_platform.supports(plat_name):
                if base_field not in fields_dict or not isinstance(fields_dict[base_field], list):
                    existing = fields_dict.get(base_field)
                    fields_dict[base_field] = (
                        [str(existing)] if existing else []
                    )
                val = fields_dict[key]
                if isinstance(val, list):
                    fields_dict[base_field].extend(val)
                elif val:
                    fields_dict[base_field].append(str(val))
            del fields_dict[key]

    official_funcs: list[str] = []
    for func_name in funcs:
        base_name = func_name.removesuffix("_powershell")
        if base_name in KNOWN_ALL_FUNCS and base_name not in official_funcs:
            official_funcs.append(base_name)
    funcs = official_funcs

    known_fields = sorted(KNOWN_REQUIRED_FIELDS)
    known_funcs = sorted(KNOWN_REQUIRED_FUNCS)

    if missing_fields := set(known_fields).difference(fields_dict.keys()):
        raise PackageException(
            f"missing fields: {list(missing_fields)}",
            pkg_name=pkg_name,
            pkgbuild=str(pkgbuild_path),
        )
    if missing_funcs := set(known_funcs).difference(funcs):
        raise PackageException(
            f"missing functions: {list(missing_funcs)}",
            pkg_name=pkg_name,
            pkgbuild=str(pkgbuild_path),
        )

    for field_key in ("depends", "installed_dependencies", "inverse_depends"):
        if field_key in fields_dict:
            raw_val = fields_dict[field_key]
            if not isinstance(raw_val, list):
                raw_val = [str(raw_val)] if raw_val else []
            fields_dict[field_key] = [
                ("custom:" + dep if ":" not in dep else dep) for dep in raw_val
            ]

    if "platform" in fields_dict:
        from archdots.core.platforms.registry import get_platform_by_name

        if not get_platform_by_name(fields_dict["platform"]):
            raise PackageException(
                f'invalid platform: {fields_dict["platform"]}',
                pkg_name=pkg_name,
                pkgbuild=str(pkgbuild_path),
            )

    if "elevated" in fields_dict and str(fields_dict["elevated"]).lower() not in [
        "true",
        "false",
    ]:
        raise PackageException(
            f'invalid value for field elevated: {fields_dict["elevated"]}',
            pkg_name=pkg_name,
            pkgbuild=str(pkgbuild_path),
        )

    # Filter fields_dict to only include fields known by the Package dataclass
    allowed_fields = [
        "description",
        "url",
        "depends",
        "installed_dependencies",
        "inverse_depends",
        "source",
        "platform",
        "source_on_check",
        "elevated",
    ]
    filtered_fields = {k: v for k, v in fields_dict.items() if k in allowed_fields}

    return package_cls(
        name=pkg_name,
        pkgbuild=str(pkgbuild_path),
        available_functions=funcs,
        kind=kind,
        **filtered_fields,
    )


def get_packages(folder: str | Path, package_from_path_fn, ignore_platform=False):
    filtered_packages = []
    for root, dirs, files in os.walk(folder, topdown=True):
        dirs[:] = [d for d in dirs if not d.startswith("_")]
        if "PKGBUILD" not in files:
            continue
        dirs[:] = []
        filtered_packages.append(root)

    packages = [
        package_from_path_fn(pkgbuild_path) for pkgbuild_path in filtered_packages
    ]
    if ignore_platform:
        return packages

    from archdots.core.platforms.registry import get_current_platform

    current_platform = get_current_platform()
    return list(filter(lambda pkg: current_platform.supports(pkg.platform), packages))
