import os

PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(PACKAGE)
HOOKS = os.path.join(PACKAGE, "hooks")
SHARED = os.path.join(PACKAGE, "shared")
REPORT_HEAD = os.path.join(SHARED, "report-head.html")
TRANSCRIPTS = os.path.join(PACKAGE, "transcripts")
LANDED_TABLES = os.path.join(TRANSCRIPTS, "landed-tables.json")
SKILLS = os.path.join(ROOT, "skills")
SETTINGS = os.path.join(ROOT, "settings")
SETTINGS_SAMPLE = os.path.join(SETTINGS, "settings.sample.json")
PLUGIN_HOOKS = os.path.join(ROOT, "hooks", "hooks.json")
PLUGIN_MANIFEST = os.path.join(ROOT, ".claude-plugin", "plugin.json")
MESSAGES_DEFAULTS = os.path.join(ROOT, "messages", "defaults.json")
TESTS = os.path.join(ROOT, "tests")
INTEGRATION = os.path.join(ROOT, "integration")
INTEGRATION_DATA = os.path.join(INTEGRATION, "data")


def skill_folder(name: str) -> str:
    return os.path.join(SKILLS, name)
