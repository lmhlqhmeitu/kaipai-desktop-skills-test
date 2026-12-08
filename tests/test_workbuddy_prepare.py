import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "connectors/workbuddy"))
from prepare import prepare


class WorkBuddyPrepareTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.source = self.home / "candidate"
        self.source.write_bytes(b"new connector")
        self.config = self.home / ".workbuddy/mcp.json"
        self.config.parent.mkdir()
        self.skills = ROOT / "skills"

    def test_first_install_then_update_skills_with_existing_connection(self):
        self.config.write_text('{"mcpServers":{"another-tool":{}}}')
        binary = prepare(self.source, self.skills, self.home)
        self.assertEqual(binary.read_bytes(), self.source.read_bytes())
        for disabled in (False, True):
            servers = {"another-tool": {}, "kaipai-desktop": {"disabled": disabled}}
            config = json.dumps({"mcpServers": servers}).encode()
            self.config.write_bytes(config)
            binary.write_bytes(b"existing connector")
            names = ("kaipai-one-click-pack", "kaipai-dynamic-subtitle")
            for name in names:
                (self.config.parent / "skills" / name / "SKILL.md").write_text("old")
            self.assertIsNone(prepare(self.source, self.skills, self.home))
            for name in names:
                self.assertEqual((self.config.parent / "skills" / name / "SKILL.md").read_bytes(),
                                 (self.skills / name / "SKILL.md").read_bytes())
            self.assertEqual(self.config.read_bytes(), config)
            self.assertEqual(binary.read_bytes(), b"existing connector")

    def test_explicit_skill_update_or_unreadable_configuration(self):
        self.assertIsNone(prepare(self.source, self.skills, self.home, skills_only=True))
        self.assertFalse(self.config.exists())
        self.config.write_bytes(b"invalid JSON")
        self.assertIsNone(prepare(self.source, self.skills, self.home))
        self.assertEqual(self.config.read_bytes(), b"invalid JSON")
        self.assertFalse((self.home / "Library/Application Support/Kaipai/WorkBuddy/kaipai-workbuddy").exists())
