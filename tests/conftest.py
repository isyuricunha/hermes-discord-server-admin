"""Test helpers: load the repo-root __init__.py as an importable module.

Mirrors the pattern used by other Hermes plugin repos (see
hermes-fishaudio-plugin) — plugin.yaml/__init__.py sit at the repo
root to match how ``hermes plugins install <ref>`` resolves a plugin
when no subdirectory is given, which isn't a normal Python package
import target.
"""

import importlib.util
from pathlib import Path


def _load_plugin_module():
    repo_root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("discord_server_admin", repo_root / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
