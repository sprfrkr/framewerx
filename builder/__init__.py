"""
framewerx — zero-dependency YouTube-to-decision-library builder package.

Deterministic Python pipeline for initializing, discovering, ingesting,
anchoring, validating, compiling, evaluating, and publishing standalone
evidence-verified reference libraries.
"""

from __future__ import annotations

import os
from pathlib import Path

__version__ = "0.2.0"

# Portable default publish root: env override FRAMEWERX_LIBRARY_ROOT or ./libraries
FRAMEWORK_ROOT_DEFAULT = os.environ.get("FRAMEWERX_LIBRARY_ROOT") or str(Path.cwd() / "libraries")
