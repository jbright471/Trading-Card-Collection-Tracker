import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEDULED_REPORT_DEFAULTS = {
    "ALERT_THRESHOLD_PERCENT": "10.0",
    "WISHLIST_COOLDOWN_DAYS": "7",
    "HISTORY_RETENTION_DAYS": "90",
}


def read_env_defaults():
    defaults = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, value = line.split("=", 1)
            defaults[name] = value
    return defaults


class ContainerConfigTests(unittest.TestCase):
    def test_scheduled_report_defaults_are_exposed_in_example_env(self):
        defaults = read_env_defaults()

        for name, expected in SCHEDULED_REPORT_DEFAULTS.items():
            self.assertEqual(defaults.get(name), expected)

    def test_compose_passes_scheduled_report_settings_to_container(self):
        compose = (ROOT / "compose.yml").read_text(encoding="utf-8")

        for name, default in SCHEDULED_REPORT_DEFAULTS.items():
            interpolation = rf"^\s+{name}: \$\{{{name}:-{re.escape(default)}\}}\s*$"
            self.assertRegex(compose, re.compile(interpolation, re.MULTILINE))

    def test_readme_documents_scheduled_report_defaults(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        for name, default in SCHEDULED_REPORT_DEFAULTS.items():
            table_entry = rf"^\| `{name}` \| `{re.escape(default)}` \|"
            self.assertRegex(readme, re.compile(table_entry, re.MULTILINE))


if __name__ == "__main__":
    unittest.main()
