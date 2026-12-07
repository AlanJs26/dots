"""Abstract base class and utilities for package managers."""

from abc import ABC, abstractmethod
from typing import Any
from archdots.utils.decorators import SingletonMeta


class PackageManager(ABC, metaclass=SingletonMeta):
    """Abstract base class for package manager implementations.
    
    Each package manager (pacman, winget, scoop, etc.) inherits from this class
    and implements the required abstract methods.
    """

    def __init__(self, name: str) -> None:
        """Initialize package manager.
        
        Args:
            name: Package manager name (e.g., 'pacman', 'winget', 'scoop')
        """
        self.name = name

    @abstractmethod
    def install(self, packages: list[str], force: bool = False) -> bool:
        """Install packages.
        
        Args:
            packages: List of package names to install
            force: Force installation even if package exists
            
        Returns:
            True if successful, False otherwise
        """
        raise NotImplementedError

    @abstractmethod
    def uninstall(self, packages: list[str]) -> bool:
        """Uninstall packages.
        
        Args:
            packages: List of package names to uninstall
            
        Returns:
            True if successful, False otherwise
        """
        raise NotImplementedError

    @abstractmethod
    def is_available(self) -> bool:
        """Check if this package manager is available on the system.
        
        Returns:
            True if package manager is installed and available, False otherwise
        """
        raise NotImplementedError

    @abstractmethod
    def get_installed(self, use_memo: bool = False, by_user: bool = True) -> list[str]:
        """Get list of installed packages.
        
        Args:
            use_memo: Use cached result if available
            by_user: Filter to user-installed packages
            
        Returns:
            List of installed package names
        """
        raise NotImplementedError

    def is_installed(self, package: str, use_memo: bool = False) -> bool:
        """Check if a specific package is installed.
        
        Args:
            package: Package name to check
            use_memo: Use cached results
            
        Returns:
            True if installed, False otherwise
        """
        return package in self.get_installed(use_memo, by_user=False)

    def is_installed_in_data(self, package: str, installed_data: list[str]) -> bool:
        """Check if a package is in the provided installed data list.
        
        Args:
            package: Package name to check
            installed_data: List of installed package names (should be from by_user=False)
            
        Returns:
            True if in data, False otherwise
        """
        return package in installed_data

    def is_managed(self, installed_pkg: str, configured_pkgs: list[str]) -> bool:
        """Check if an installed package is considered managed by the configuration.
        
        Args:
            installed_pkg: Name of the installed package (from get_installed(by_user=True))
            configured_pkgs: List of package names in the config
            
        Returns:
            True if managed, False otherwise
        """
        return installed_pkg in configured_pkgs

    def get_ignored_packages(self, use_memo: bool = False) -> set[str]:
        """Get set of package names that this manager should ignore.
        
        Used to resolve priority conflicts between managers (e.g. Apt ignoring Deb packages).
        """
        return set()

    def get_auto_installed(self, use_memo: bool = False) -> list[str]:
        """Get list of packages installed automatically or serving purely as dependencies."""
        return []
