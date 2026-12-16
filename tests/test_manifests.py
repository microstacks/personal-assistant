# Copyright 2026 Infranet Technologies, PBC
# Author: Ashish Thakwani

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
HOSTED = ["openai/*", "anthropic/*", "google/*", "xai/*"]


def load(path):
    return json.loads((ROOT / path).read_text())


def environment(block):
    return {entry["key"]: entry["value"] for entry in block.get("env", [])}


class AssistantStack(unittest.TestCase):
    def setUp(self):
        self.files = {
            "/" + "/".join(f.parent.relative_to(ROOT).parts): json.loads(f.read_text())
            for f in ROOT.rglob(".block")
        }

    def test_paths_links_and_persistence(self):
        for path, spec in self.files.items():
            self.assertEqual(spec["path"], path)
            if link := spec.get("link"):
                self.assertTrue(link.startswith("personal-assistant/"))
                target = self.files[link.removeprefix("personal-assistant")]
                self.assertEqual(spec["image"], target["image"])
                self.assertEqual(spec["endpoints"], target["endpoints"])
                self.assertNotIn("volumes", spec)
        for path in ("/", "/agent", "/automation", "/automation/database",
                     "/automation/vector", "/runtime-keys"):
            self.assertTrue(self.files[path]["volumes"])

    def test_only_the_router_exposes_a_port(self):
        router = load(".stack")
        self.assertEqual(router["endpoints"], [{"port": 80, "protocol": "tcp"}])
        components = {path for path, spec in self.files.items() if spec["type"] == "component"}
        self.assertEqual(components, {"/", "/automation"})
        for spec in self.files.values():
            for endpoint in spec["endpoints"]:
                self.assertFalse(endpoint.get("router"))
            for volume in spec.get("volumes", []):
                self.assertEqual(volume["type"], "volume")

    def test_chat_uses_only_the_hosted_agent(self):
        chat = environment(self.files["/"])
        agent = environment(self.files["/agent"])
        config = json.loads(agent["ASSISTANT_OPENCLAW_CONFIG"])
        defaults = config["agents"]["defaults"]
        self.assertEqual(list(defaults["models"]), HOSTED)
        self.assertEqual(defaults["modelPolicy"]["allow"], HOSTED)
        self.assertIn(defaults["model"]["primary"].split("/")[0] + "/*", HOSTED)
        self.assertNotIn("models", config)
        self.assertNotIn("/model", self.files)
        self.assertNotIn("/agent/model", self.files)
        self.assertNotIn("com.microstacks.require.endpoint", agent)
        self.assertEqual(chat["ENABLE_PERSISTENT_CONFIG"], "false")
        self.assertEqual(chat["ENABLE_OLLAMA_API"], "false")
        self.assertNotIn("OLLAMA_BASE_URL", chat)
        self.assertEqual(chat["ASSISTANT_PROVIDER_BRIDGE"], "true")
        self.assertEqual(chat["ENABLE_OPENAI_API"], "false")
        self.assertNotIn("OPENAI_API_BASE_URLS", chat)
        self.assertNotIn("OPENAI_API_KEYS", chat)
        self.assertEqual(chat["ENABLE_OPENAI_API_PASSTHROUGH"], "false")
        self.assertEqual(chat["ASSISTANT_GATEWAY_TOKEN"], agent["OPENCLAW_GATEWAY_TOKEN"])
        self.assertEqual(config["gateway"]["bind"], "loopback")
        self.assertEqual(config["gateway"]["port"], 18790)
        self.assertEqual(self.files["/agent"]["endpoints"], [{"port": 18789, "protocol": "tcp"}])
        self.assertIn("exec node /opt/microstacks/providers/bridge.mjs", self.files["/agent"]["args"][1])
        self.assertEqual(urlsplit(chat["SEARXNG_QUERY_URL"]).port,
                         self.files["/search"]["endpoints"][0]["port"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for config migration tests")
    def test_hosted_config_preserves_existing_accounts_and_models(self):
        command = shlex.split(self.files["/agent"]["args"][1])
        self.assertEqual(command[:2], ["node", "-e"])
        env = dict(os.environ, ASSISTANT_OPENCLAW_CONFIG=environment(
            self.files["/agent"])["ASSISTANT_OPENCLAW_CONFIG"])
        with TemporaryDirectory() as directory:
            settings = Path(directory) / "openclaw.json"

            def startup():
                subprocess.run([*command[:3], str(settings)], env=env, check=True,
                               capture_output=True, text=True)
                return json.loads(settings.read_text())

            seeded = startup()
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
            auth = {"profiles": {"openai:existing": {"provider": "openai", "mode": "oauth"}}}
            settings.write_text(json.dumps({
                "auth": auth,
                "models": {"providers": {"ollama": {}, "google": {}}},
                "agents": {
                    "defaults": {"model": "ollama/qwen3.5:2b", "models": {"ollama/qwen3.5:2b": {}}},
                    "entries": {"main": {
                        "model": {"primary": "google/gemini-test", "fallbacks": ["ollama/qwen3.5:2b", "xai/grok-test"]},
                        "modelPolicy": {"allow": []},
                        "subagents": {"model": "ollama/qwen3.5:2b"},
                    }},
                },
            }))
            migrated = startup()
            self.assertEqual(migrated["auth"], auth)
            self.assertEqual(migrated["models"]["providers"], {"google": {}})
            self.assertEqual(migrated["agents"]["defaults"]["model"], seeded["agents"]["defaults"]["model"])
            self.assertEqual(list(migrated["agents"]["defaults"]["models"]), HOSTED)
            main = migrated["agents"]["entries"]["main"]
            self.assertEqual(main["model"], {"primary": "google/gemini-test", "fallbacks": []})
            self.assertEqual(main["modelPolicy"]["allow"], HOSTED)
            self.assertNotIn("model", main["subagents"])
            self.assertEqual(startup(), migrated)

    def test_agent_tools_stay_within_the_workspace_and_public_web(self):
        config = json.loads(environment(self.files["/agent"])["ASSISTANT_OPENCLAW_CONFIG"])
        tools = config["tools"]
        self.assertEqual(set(tools["allow"]), {"ls", "read", "write", "edit", "web_fetch"})
        self.assertEqual(tools["deny"], ["apply_patch"])
        self.assertTrue(tools["fs"]["workspaceOnly"])
        self.assertEqual(tools["exec"]["mode"], "deny")
        self.assertFalse(tools["elevated"]["enabled"])
        self.assertEqual(config["agents"]["defaults"]["models"]["openai/*"],
                         {"agentRuntime": {"id": "openclaw"}})
        self.assertFalse(config["gateway"]["controlUi"]["enabled"])

    def test_automation_urls_and_credentials(self):
        automation = self.files["/automation"]
        n8n = environment(automation)
        postgres = environment(self.files["/automation/database"])
        self.assertEqual(automation["mode"], "absolute")
        self.assertEqual(n8n["DB_POSTGRESDB_HOST"], "127.0.0.1")
        self.assertEqual(n8n["DB_POSTGRESDB_PASSWORD"], postgres["POSTGRES_PASSWORD"])
        self.assertEqual(n8n["DB_POSTGRESDB_DATABASE"], postgres["POSTGRES_DB"])
        self.assertEqual(n8n["DB_POSTGRESDB_USER"], postgres["POSTGRES_USER"])
        self.assertEqual(urlsplit(n8n["WEBHOOK_URL"]).path, n8n["N8N_PATH"])
        self.assertEqual(self.files["/automation/vector"]["endpoints"][0]["port"], 6333)

    def test_no_plaintext_credentials(self):
        provider = environment(self.files["/runtime-keys"])
        origin = "secret://127.0.0.1:" + provider["MICROSTACKS_SECRET_PORT"] + "/"
        for path, keys in {
            "/": ("WEBUI_SECRET_KEY", "ASSISTANT_GATEWAY_TOKEN"),
            "/agent": ("OPENCLAW_GATEWAY_TOKEN",),
            "/automation": ("DB_POSTGRESDB_PASSWORD", "N8N_ENCRYPTION_KEY"),
            "/automation/database": ("POSTGRES_PASSWORD",),
        }.items():
            settings = environment(self.files[path])
            for key in keys:
                self.assertTrue(settings[key].startswith(origin))


if __name__ == "__main__":
    unittest.main()
