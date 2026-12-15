# Copyright 2026 Infranet Technologies, PBC
# Author: Ashish Thakwani

import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]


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

    def test_chat_and_agent_share_the_pinned_model(self):
        chat = environment(self.files["/"])
        agent = environment(self.files["/agent"])
        config = json.loads(agent["ASSISTANT_OPENCLAW_CONFIG"])
        model = config["models"]["providers"]["ollama"]
        self.assertEqual(model["baseUrl"], chat["OLLAMA_BASE_URL"])
        self.assertEqual(model["models"][0]["id"], chat["DEFAULT_MODELS"])
        self.assertEqual(config["agents"]["defaults"]["model"]["primary"],
                         "ollama/" + chat["DEFAULT_MODELS"])
        self.assertEqual(self.files["/agent/model"]["link"], "personal-assistant/model")
        self.assertEqual(config["tools"]["deny"], ["*"])
        self.assertFalse(config["gateway"]["controlUi"]["enabled"])
        self.assertEqual(chat["OPENAI_API_KEYS"], agent["OPENCLAW_GATEWAY_TOKEN"])
        self.assertEqual(urlsplit(chat["SEARXNG_QUERY_URL"]).port,
                         self.files["/search"]["endpoints"][0]["port"])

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
            "/": ("WEBUI_SECRET_KEY", "OPENAI_API_KEYS"),
            "/agent": ("OPENCLAW_GATEWAY_TOKEN",),
            "/automation": ("DB_POSTGRESDB_PASSWORD", "N8N_ENCRYPTION_KEY"),
            "/automation/database": ("POSTGRES_PASSWORD",),
        }.items():
            settings = environment(self.files[path])
            for key in keys:
                self.assertTrue(settings[key].startswith(origin))


if __name__ == "__main__":
    unittest.main()
