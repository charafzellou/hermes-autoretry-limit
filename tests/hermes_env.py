"""Shared by the helper scripts that need a real Hermes (not by the unit tests)."""
import importlib.util
import os
import sys
from pathlib import Path


def find_hermes() -> None:
    """Make Hermes importable: as it is if this Python already can, else from the source
    folder of a standard install."""
    if importlib.util.find_spec("hermes_constants"):
        return
    homes = [Path(os.environ["LOCALAPPDATA"]) / "hermes"] if os.environ.get("LOCALAPPDATA") else []
    for home in homes + [Path.home() / ".hermes"]:
        source = home / "hermes-agent"
        if (source / "hermes_constants.py").is_file():
            sys.path.insert(0, str(source))
            return
    raise SystemExit("Hermes not found. Run this script with Hermes's own Python "
                     "(see docs/installation.md, step 6).")


def load_plugin(root: Path):
    """The plugin in folder ``root``, loaded the way the generated cron script does it."""
    spec = importlib.util.spec_from_file_location(
        "autoresume_plugin", root / "__init__.py", submodule_search_locations=[str(root)])
    plugin = importlib.util.module_from_spec(spec)
    sys.modules["autoresume_plugin"] = plugin
    spec.loader.exec_module(plugin)
    return plugin
