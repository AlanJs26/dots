import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from html.parser import HTMLParser

from archdots.core.exceptions import PackageException
from archdots.utils.validation import is_url_valid


GITHUB_REPO_REGEX = re.compile(
    r"(https?:\/\/)?github\.com\/(?P<user>[^\/]+?)\/(?P<repo>[^\/]+?)(\.git)?\/?$"
)


def _downloaded_file_path(cache_folder: str, source: str) -> str:
    parsed_path = urllib.parse.urlsplit(source).path
    filename = os.path.basename(parsed_path) or os.path.basename(source)
    return os.path.join(cache_folder, filename)


def _download_url(url: str, dest_path: str, package) -> str:
    """Download a URL to dest_path, converting network/IO failures into PackageException."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "archdots/0.1.0 (urllib)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response, open(dest_path, "wb") as out_file:
            shutil.copyfileobj(response, out_file)
    except urllib.error.HTTPError as e:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise PackageException(
            f"Failed to download source '{url}': HTTP {e.code} {e.reason}",
            package,
        ) from e
    except urllib.error.URLError as e:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise PackageException(
            f"Failed to download source '{url}': {e.reason}",
            package,
        ) from e
    except OSError as e:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise PackageException(
            f"Failed to save source '{url}' to '{dest_path}': {e}",
            package,
        ) from e
    return dest_path


def _clone_git_source(cache_folder: str, source: str, downloaded_file: str, package=None) -> str:
    basename = downloaded_file.rsplit(".", 1)[0]
    folder_path = os.path.join(cache_folder, basename)
    if os.path.exists(folder_path) and cache_folder in folder_path:
        shutil.rmtree(folder_path)

    result = subprocess.run(["git", "clone", source, folder_path], check=False)
    if result.returncode != 0:
        raise PackageException(f"Failed to clone git source '{source}'", package)
    return folder_path


def _extract_tar_source(cache_folder: str, downloaded_file: str, package) -> str:
    import tarfile

    with tarfile.open(downloaded_file) as archive:
        if not (files := archive.getnames()):
            raise PackageException(
                f'Could not extract tar file "{downloaded_file}". Tar file is empty',
                package,
            )

        tar_root = files[0]
        if all(item.startswith(tar_root) for item in files):
            sourced = os.path.join(cache_folder, tar_root)
            archive.extractall(cache_folder, filter="data")
        else:
            sourced = os.path.splitext(downloaded_file)[0]
            os.makedirs(sourced, exist_ok=True)
            archive.extractall(sourced, filter="data")

    os.remove(downloaded_file)
    return sourced


def _extract_zip_source(cache_folder: str, downloaded_file: str, package) -> str:
    from zipfile import ZipFile

    with ZipFile(downloaded_file) as archive:
        if not (files := archive.namelist()):
            raise PackageException(
                f'Could not extract tar file "{downloaded_file}". Tar file is empty',
                package,
            )

        zip_root = files[0]
        if all(item.startswith(zip_root) for item in files):
            sourced = os.path.join(cache_folder, zip_root)
            archive.extractall(cache_folder)
        else:
            sourced = os.path.splitext(downloaded_file)[0]
            os.makedirs(sourced, exist_ok=True)
            archive.extractall(sourced)

    os.remove(downloaded_file)
    return sourced


class SourceHandler(ABC):
    """Base contract for source handlers."""

    @classmethod
    @abstractmethod
    def matches(cls, source: str) -> bool:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        raise NotImplementedError


class _AurPkgSrcsParser(HTMLParser):
    """Extract (text, href) links inside #pkgsrcslist li elements on AUR package pages."""

    def __init__(self) -> None:
        super().__init__()
        self._pkgsrcs_depth = 0
        self._in_li = False
        self._current_href: str | None = None
        self._text_parts: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if self._pkgsrcs_depth == 0:
            if attr_map.get("id") == "pkgsrcslist":
                self._pkgsrcs_depth = 1
            return

        self._pkgsrcs_depth += 1
        if tag == "li":
            self._in_li = True
        elif self._in_li and tag == "a" and "href" in attr_map:
            self._current_href = attr_map["href"]
            self._text_parts = []

    def handle_endtag(self, tag: str) -> None:
        if self._pkgsrcs_depth == 0:
            return

        if tag == "a" and self._current_href is not None:
            text = "".join(self._text_parts).strip()
            self.links.append((text, self._current_href))
            self._current_href = None
            self._text_parts = []
        elif tag == "li":
            self._in_li = False

        self._pkgsrcs_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._current_href is not None:
            self._text_parts.append(data)


class AurSource(SourceHandler):
    """Resolve and download files listed in #pkgsrcslist on an AUR package page."""

    SCHEME = "aur://"

    @classmethod
    def matches(cls, source: str) -> bool:
        return source.startswith(cls.SCHEME)

    @classmethod
    def resolve_url(cls, source: str, package) -> str:
        spec = source[len(cls.SCHEME) :]
        pkg_name, sep, pattern = spec.partition("/")
        if not pkg_name or not sep or not pattern:
            raise PackageException(
                f"Invalid AUR source '{source}': expected aur://<package>/<regex>",
                package,
            )

        try:
            regex = re.compile(pattern)
        except re.error as e:
            raise PackageException(
                f"Invalid regex in AUR source '{source}': {e}",
                package,
            ) from e

        page_url = f"https://aur.archlinux.org/packages/{urllib.parse.quote(pkg_name)}"
        req = urllib.request.Request(
            page_url,
            headers={"User-Agent": "archdots/0.1.0 (urllib)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                html = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raise PackageException(
                f"Failed to fetch AUR package page '{page_url}': HTTP {e.code} {e.reason}",
                package,
            ) from e
        except urllib.error.URLError as e:
            raise PackageException(
                f"Failed to fetch AUR package page '{page_url}': {e.reason}",
                package,
            ) from e

        parser = _AurPkgSrcsParser()
        parser.feed(html)

        for text, href in parser.links:
            if regex.search(text):
                return urllib.parse.urljoin("https://aur.archlinux.org", href)

        raise PackageException(
            f"No source file matching '{pattern}' found in AUR package '{pkg_name}'",
            package,
        )

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        resolved_url = cls.resolve_url(source, package)
        if not is_url_valid(resolved_url):
            raise PackageException(
                f"Resolved AUR source URL '{resolved_url}' is not a valid url",
                package,
            )

        handler = next(
            (
                source_handler
                for source_handler in SOURCE_HANDLERS
                if source_handler is not cls and source_handler.matches(resolved_url)
            ),
            None,
        )
        if not handler:
            raise PackageException(f"no source handler found for {resolved_url}", package)

        return handler.fetch(cache_folder, resolved_url, package)


class GithubRepoSource(SourceHandler):
    """Handle plain GitHub repository URLs by downloading zipball."""

    @classmethod
    def matches(cls, source: str) -> bool:
        return re.match(GITHUB_REPO_REGEX, source) is not None

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        match = re.match(GITHUB_REPO_REGEX, source)
        if not match:
            raise PackageException(f"{source} is not a valid github repository url", package)

        zipball_source = (
            f"https://api.github.com/repos/{match.group('user')}/"
            f"{match.group('repo')}/zipball"
        )
        return ZipSource.fetch(cache_folder, zipball_source, package)


class GitSource(SourceHandler):
    @classmethod
    def matches(cls, source: str) -> bool:
        return source.endswith(".git")

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        downloaded_file = _downloaded_file_path(cache_folder, source)
        return _clone_git_source(cache_folder, source, downloaded_file, package)


class TarGzSource(SourceHandler):
    @classmethod
    def matches(cls, source: str) -> bool:
        path = urllib.parse.urlsplit(source).path
        return path.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2"))

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        downloaded_file = _downloaded_file_path(cache_folder, source)
        _download_url(source, downloaded_file, package)
        return _extract_tar_source(cache_folder, downloaded_file, package)


class ZipSource(SourceHandler):
    @classmethod
    def matches(cls, source: str) -> bool:
        path = urllib.parse.urlsplit(source).path
        return path.endswith(".zip") or path.endswith("zipball")

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        downloaded_file = _downloaded_file_path(cache_folder, source)
        _download_url(source, downloaded_file, package)
        return _extract_zip_source(cache_folder, downloaded_file, package)


class DirectDownloadSource(SourceHandler):
    """Fallback handler for plain downloadable files."""

    @classmethod
    def matches(cls, source: str) -> bool:
        return True

    @classmethod
    def fetch(cls, cache_folder: str, source: str, package) -> str:
        downloaded_file = _downloaded_file_path(cache_folder, source)
        _download_url(source, downloaded_file, package)
        return downloaded_file


SOURCE_HANDLERS: tuple[type[SourceHandler], ...] = (
    AurSource,
    GithubRepoSource,
    GitSource,
    TarGzSource,
    ZipSource,
    DirectDownloadSource,
)


def fetch_sources(package) -> list[str]:
    """Download and extract package sources into the package cache folder."""
    sourced_paths: list[str] = []

    cache_folder = package.get_cache_folder()
    os.makedirs(cache_folder, exist_ok=True)

    for source in package.source:
        if not AurSource.matches(source) and not is_url_valid(source):
            raise PackageException(f"{source} is not a valid url", package)

        handler = next(
            (source_handler for source_handler in SOURCE_HANDLERS if source_handler.matches(source)),
            None,
        )
        if not handler:
            raise PackageException(f"no source handler found for {source}", package)

        sourced_paths.append(handler.fetch(cache_folder, source, package))

    return sourced_paths
