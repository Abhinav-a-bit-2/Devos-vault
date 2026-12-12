import json
import re
import unittest
from pathlib import Path

from devos import __version__

ROOT = Path(__file__).resolve().parent.parent


class ReleaseTests(unittest.TestCase):
    def test_web_package_matches_the_python_version(self):
        package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["version"], __version__, "Bump web/package.json with devos.__version__")

    def test_changelog_has_a_section_for_this_version(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## \[{re.escape(__version__)}\] - \d{{4}}-\d{{2}}-\d{{2}}$")


if __name__ == "__main__":
    unittest.main()
