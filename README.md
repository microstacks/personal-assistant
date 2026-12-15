<!-- Copyright 2026 Infranet Technologies, PBC; Author: Ashish Thakwani -->

# Personal AI Assistant

One Block Stack for chat, a private agent, and workflows. Caddy is the router.
The Ollama image already contains Qwen 3.5 2B, so the first deploy pulls the
container image but does not separately run `ollama pull`.

```text
/                                 Open WebUI
|-- model                         Ollama
|-- search                        SearXNG
|-- agent                         OpenClaw
|   |-- model                      link to /model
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
repository:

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
  account. Choose `qwen3.5:2b` for direct chat. Enable **Web Search** in a
  chat to use SearXNG. Search terms are sent to upstream search engines;
  local Ollama inference itself does not require a cloud model provider.
- **Agent:** Choose the model whose ID starts with `openclaw` in Open WebUI.
  The agent uses the same local Ollama server. Its separate dashboard,
  elevated tools, shell/filesystem tools, scheduled heartbeat, and
  messaging integrations are not enabled in this baseline.
- **Automation:** Open [n8n](http://127.0.0.1:8080/automation/) and create its
  owner account. n8n stores workflows in PostgreSQL. Its Qdrant node can use
  `http://127.0.0.1:6333`. Qdrant starts empty; choose a collection and an
  embeddings model when you build a workflow. Workflows run when you
  configure them; Chat and the agent do not automatically trigger n8n.

Do not deploy this configuration on `0.0.0.0`. The editor URLs and HTTP
cookie settings are for a private SSH tunnel, not public HTTPS or public
webhooks. Do not expose the model, agent, database, or search ports.

## Size

Start with **8 dedicated vCPUs, 32 GiB RAM, and at least 100 GB of SSD** for a
one-user CPU deployment. **4 vCPUs and 16 GiB** can be used for a short
functional test; longer prompts and OpenClaw responses will be slower.
The default 2B model is for trying the stack, not unattended tool use.
The stack does not request a GPU. Verify GPU device assignment to the Ollama
task before provisioning a GPU Droplet for a larger model.

Keep the named volumes together when backing up or restoring the stack.
In particular, losing the runtime-keys volume would invalidate existing
database and n8n credentials. `stack kill -r` removes the Vector Map, not
the volumes.

## Verify

From this Block Stack directory, run `python3 -m unittest discover -s tests`
to check the manifests. On the Droplet, verify in this order:

1. Send a short message to `qwen3.5:2b` in Open WebUI.
2. Enable Web Search and check that the answer contains citations.
3. Select the OpenClaw model and send another short message.
4. Open n8n, run a workflow with a Manual Trigger, and check its Qdrant
   connection using `http://127.0.0.1:6333`.

The local ARM64 Sandbox checks covered staging, bundled model discovery,
SearXNG JSON search, PostgreSQL startup, and n8n-to-Qdrant connectivity.
Open WebUI chat, OpenClaw inference, and the n8n editor still need an
end-to-end run on the Droplet.
