<!-- Copyright 2026 Infranet Technologies, PBC; Author: Ashish Thakwani -->

# Personal AI Assistant

One Block Stack for chat, a private agent, and workflows. Caddy is the router.
Chat uses hosted OpenAI, Anthropic, Google Gemini, or xAI Grok models through
OpenClaw. The stack does not run a local model server.

```text
/                                 Open WebUI
|-- search                        SearXNG
|-- agent                         OpenClaw
|   `-- credentials                link to /runtime-keys
|-- automation                     n8n
|   |-- database                   PostgreSQL
|   |   `-- credentials            link to /runtime-keys
|   |-- vector                     Qdrant
|   `-- credentials                link to /runtime-keys
`-- runtime-keys                    persistent generated credentials
```

## Deploy on a Droplet

Use Ubuntu 24.04 LTS and a current Microstacks release with startup secret
handoff support. Keep this first deployment private. Only SSH needs to be
reachable from your machine, and no public HTTP listener is needed.

From the Droplet, install Microstacks and deploy from the public GitHub
repository. For a development checkout, first publish the
[Assistant images](docs/provider-connections.md#build-images).

```sh
curl -sSL https://install.microstacks.com | sh
sudo stack deploy github.com/microstacks/personal-assistant 127.0.0.1
sudo stack ps -r personal-assistant.microstacks.local
```

From a local checkout of this Block Stack, use
`stack deploy --stack . personal-assistant 127.0.0.1` instead of the GitHub
command. Port 80 must be free on the target's loopback. Use a fresh host so
this test does not share a listener with other apps.

From your own computer, open a tunnel to the Droplet:

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:80 USER@DROPLET_IP
```

- **Chat:** Open [Open WebUI](http://127.0.0.1:8080/) and create the first
  account. In **Admin Settings > Connections**, connect a provider and choose
  one of its available models in the chat picker. Enable **Web Search** to query
  SearXNG. Chat requests go to your
  selected provider, and search terms go to upstream search engines.
- **Agent:** The agent can list, read, create, and edit files in its own
  workspace and retrieve public web pages.
  Shell execution, browser control, privileged tools, the separate dashboard,
  scheduled heartbeat, and messaging integrations remain off. Only grant
  access to people you trust with the shared agent workspace. Existing agent
  volumes keep their saved tool policy and sign-in; these defaults apply to
  newly created agent configs.
- **Automation:** Open [n8n](http://127.0.0.1:8080/automation/) and create its
  owner account. n8n stores workflows in PostgreSQL. Its Qdrant node can use
  `http://127.0.0.1:6333`. Qdrant starts empty; choose a collection and an
  embeddings model when you build a workflow. Workflows run when you
  configure them; Chat and the agent do not automatically trigger n8n.

Do not deploy this configuration on `0.0.0.0`. The editor URLs and HTTP
cookie settings are for a private SSH tunnel, not public HTTPS or public
webhooks. Do not expose the agent, database, or search ports.

## Size

For the full stack with one user, start with **4 vCPUs, 8 GiB RAM, and
160 GiB SSD**. No GPU is needed because chat inference runs at the provider.
See the [DigitalOcean Droplet sizes](https://www.digitalocean.com/pricing/droplets).

Keep the named volumes together when backing up or restoring the stack.
In particular, losing the runtime-keys volume would invalidate existing
database and n8n credentials. `stack kill -r` removes the Vector Map, not
the volumes.

## Provider Connections

The deployment owner (the first Open WebUI admin) connects providers and can
use the resulting models. OpenAI supports ChatGPT device sign-in or an API
key. Grok supports xAI device sign-in or an API key. Anthropic and Gemini use
their API keys. The browser never gets the stored provider keys or the Gateway
token. Other WebUI accounts cannot access the owner's hosted models.

Select an available model in each chat. The choice does not change the agent's
default or other chats. If a saved chat's model becomes unavailable, reconnect
the provider or select another model. **Refresh models** updates the catalog.

Existing agent volumes retain sign-ins and supported model selections. A
previous local model selection is removed, so choose a hosted model before
using that chat again. When updating an existing deployment, remove the old
Vector Map and redeploy to remove the old model vectors; keep the volumes.
Open WebUI uses the stack's connection settings on startup, so admin settings
edited in Open WebUI do not persist across restarts. Accounts and chats remain.

See [provider integration and image builds](docs/provider-connections.md).

## Verify

From this Block Stack directory, run `python3 -m unittest discover -s tests`
to check the manifests. On the Droplet, verify in this order:

1. In Open WebUI, connect a provider, select one of its models, and send a
   short message. Pick a different model in another chat and check both after
   reloading the page.
2. Enable Web Search and check that the answer contains citations.
3. Open n8n, run a workflow with a Manual Trigger, and check its Qdrant
   connection using `http://127.0.0.1:6333`.

The hosted-only setup still needs a Droplet smoke test with a connected
provider account.
