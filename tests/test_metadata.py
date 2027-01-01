"""Names that users copy or search for: the logger and the clone URL."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_loggers_use_the_plugin_name():
    manifest = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    name = re.search(r"^name: (\S+)$", manifest, re.M).group(1)
    found = {
        path.name: logger
        for path in ROOT.glob("*.py")
        for logger in re.findall(r'getLogger\("([^"]+)"\)', path.read_text(encoding="utf-8"))
    }
    assert found
    assert set(found.values()) == {"plugin." + name.replace("-", "_")}, found


def test_clone_url_names_the_repository():
    doc = (ROOT / "docs" / "installation.md").read_text(encoding="utf-8")
    assert re.findall(r"git clone (\S+)", doc) == [
        "https://github.com/charafzellou/hermes-autoretry-limit"
    ]
