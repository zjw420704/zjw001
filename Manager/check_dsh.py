"""Unit tests for DeepSeek Harness (DSH) Cordis YAML MCP & Skills adapter."""

import tempfile, unittest
from pathlib import Path
import dsh_adapter, hub, library, skill_center as sc


SAMPLE_PATCH = """# User comment preserved
- id: ui-chat
  name: "@deepseek-ai/dsh-client-ui-chat"
  config:
    enabled: true
- id: custom-js
  config:
    token: !!js process.env.DEMO_TOKEN
# BEGIN other-plugin
- insert:
    - id: other-entry
      name: "@example/other"
# END other-plugin
"""


class DshAdapterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        for prof in ("desktop", "web"):
            p = self.home / ".dsh/profiles" / prof / "cordis.patch.yml"
            p.parent.mkdir(parents=True)
            p.write_text(SAMPLE_PATCH, encoding="utf-8")
        (self.home / ".dsh/skills").mkdir(parents=True)
        hub.atomic(
            self.root / "Config/servers.json",
            hub.encode(
                {
                    "schema": 1,
                    "servers": {
                        "demo": {
                            "title": "Demo MCP",
                            "launch": {
                                "command": str(hub.PY),
                                "args": ["-B", "-m", "demo_mcp"],
                                "env": {"PYTHONUTF8": "1"},
                            },
                        }
                    },
                    "managed": {},
                }
            ),
            None,
        )
        self.h = hub.Hub(self.root, self.home, self.root / "app", True)

    def test_discovery_and_skills_root(self):
        self.assertIn("dsh_desktop", self.h.active)
        self.assertIn("dsh_web", self.h.active)
        self.assertEqual(self.h.titles["dsh_desktop"], "DSH (desktop)")
        self.assertEqual(self.h.titles["dsh_web"], "DSH (web)")
        self.assertIn("DeepSeek Harness", library.clients(self.h))
        self.assertEqual(sc.roots(self.h)["DeepSeek Harness"], self.home / ".dsh/skills")

    def test_sync_update_remove_and_rollback(self):
        h = self.h
        patch_file = h.paths["dsh_desktop"]
        before = patch_file.read_bytes()

        log = h.commit(*h.plan({("dsh_desktop", "demo"): True}))
        self.assertEqual(h.state("dsh_desktop", "demo"), "已接入")
        text = patch_file.read_text(encoding="utf-8")
        self.assertIn("# User comment preserved", text)
        self.assertIn("!!js process.env.DEMO_TOKEN", text)
        self.assertIn("# BEGIN other-plugin", text)
        self.assertIn(dsh_adapter.BEGIN_MARKER, text)
        self.assertIn("serverName: demo", text)
        self.assertIn(dsh_adapter.PLUGIN_NAME, text)

        # Remove cleanly removes fenced block
        h.commit(*h.plan({("dsh_desktop", "demo"): False}))
        self.assertEqual(h.state("dsh_desktop", "demo"), "未配置")
        removed = patch_file.read_text(encoding="utf-8")
        self.assertNotIn(dsh_adapter.BEGIN_MARKER, removed)
        self.assertIn("!!js process.env.DEMO_TOKEN", removed)

        # Re-add and rollback via backup
        log2 = h.commit(*h.plan({("dsh_web", "demo"): True}))
        self.assertEqual(h.state("dsh_web", "demo"), "已接入")
        h.commit(*h.rollback_plan(log2))
        self.assertEqual(h.state("dsh_web", "demo"), "未配置")
        self.assertEqual(h.paths["dsh_web"].read_bytes(), before)

    def test_manual_entry_not_clobbered(self):
        manual = (
            SAMPLE_PATCH
            + "\n- insert:\n"
            + "    - id: manual-demo\n"
            + '      name: "@deepseek-ai/dsh-mcp-client"\n'
            + "      config:\n"
            + "        serverName: demo\n"
            + "        transport: stdio\n"
            + '        command: "other.exe"\n'
        )
        self.h.paths["dsh_desktop"].write_text(manual, encoding="utf-8")
        self.h.refresh()
        self.assertEqual(self.h.state("dsh_desktop", "demo"), "同名冲突")
        with self.assertRaises(ValueError):
            self.h.plan({("dsh_desktop", "demo"): True})

    def test_server_name_length_guard(self):
        long_name = "a" * 33
        with self.assertRaisesRegex(ValueError, "1-32"):
            dsh_adapter.render(b"", {long_name: {"command": "python.exe"}})


if __name__ == "__main__":
    unittest.main()
