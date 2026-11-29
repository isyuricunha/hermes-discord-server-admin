"""Test helpers: load the repo-root __init__.py as an importable module.

Mirrors the pattern used by other Hermes plugin repos (see
hermes-fishaudio-plugin) — plugin.yaml/__init__.py sit at the repo
root to match how ``hermes plugins install <ref>`` resolves a plugin
when no subdirectory is given, which isn't a normal Python package
import target.
"""

import importlib.util
import sys
import uuid
from pathlib import Path


def _load_plugin_module(name=None):
    repo_root = Path(__file__).resolve().parent.parent
    name = name or "discord_server_admin_test_" + uuid.uuid4().hex
    spec = importlib.util.spec_from_file_location(name, repo_root / "__init__.py", submodule_search_locations=[str(repo_root)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# Pytest imports the root entry point as __init__ when the checkout has a
# hyphenated directory name. Give it the same package context as Hermes.
if "__init__" not in sys.modules:
    _load_plugin_module("__init__")
