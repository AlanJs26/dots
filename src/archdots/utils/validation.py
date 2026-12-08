"""Validation utilities."""

from pathlib import Path
from urllib.parse import urlparse
import re


def is_url_valid(url: str) -> bool:
    """Check if a string is a valid URL (has scheme and netloc).

    Args:
        url: URL string to validate

    Returns:
        True if valid URL, False otherwise
    """
    try:
        result = urlparse(url)
        return all([result.scheme, result.netloc])
    except AttributeError:
        return False


def is_git_url_valid(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    # SCP-style SSH URL (e.g. git@github.com:user/repo.git)
    if re.match(r"^[\w.-]+@[\w.-]+:[\w./-]+$", url):
        return True
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https", "ssh", "git") and bool(parsed.netloc):
        return True
    if parsed.scheme == "file" and bool(parsed.path):
        return True
    # Local filesystem path (e.g. /srv/git/repo.git)
    if Path(url).expanduser().exists():
        return True
    return False
    
