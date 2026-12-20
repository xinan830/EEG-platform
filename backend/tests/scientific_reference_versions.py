"""Independently pinned NumPy/SciPy reference environments for the supported Python lanes."""
import sys
from importlib.metadata import version

NUMPY_VERSION, SCIPY_VERSION = {
    (3, 10): ("2.2.6", "1.15.3"),
    (3, 11): ("2.4.6", "1.17.1"),
}.get(sys.version_info[:2], ("2.5.5", "1.18.1"))


def verify_reference_versions():
    for package, expected in (("numpy", NUMPY_VERSION), ("scipy", SCIPY_VERSION)):
        installed = version(package)
        assert installed == expected, f"{package}: expected {expected}, installed {installed}"
