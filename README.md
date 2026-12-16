<!-- Copyright 2026 Infranet Technologies, PBC; Author: Ashish Thakwani -->

# Personal AI Assistant

OpenClaw is the root application. Its native Control UI handles chat, provider
sign-in, and model selection. It uses hosted OpenAI, Anthropic, Gemini, or Grok
models. No Open WebUI, local model server, or custom image is required.
Gmail and Google Calendar are optional connections through Composio MCP.

```text
/                                 OpenClaw
|-- automation                     n8n (independent of chat)
|   |-- database                   PostgreSQL
|   |   `-- credentials            link to /runtime-keys
|   |-- vector                     Qdrant
|   `-- credentials                link to /runtime-keys
`-- runtime-keys                    persistent automation credentials
```

## Deploy on a Droplet

Use Ubuntu 24.04 LTS and a current Microstacks release with startup secret
handoff support. Only SSH needs to be reachable from your computer. Keep the
operator UI and n8n private; do not bind this stack to `0.0.0.0`.

```sh
curl -sSL https://install.microstacks.com | sh
sudo stack deploy github.com/microstacks/personal-assistant 127.0.0.1
sudo stack ps -r personal-assistant.microstacks.local
```

To test a local checkout, run
`sudo stack deploy --stack . personal-assistant 127.0.0.1` from the repository.
Port 80 must be free on the Droplet's loopback.

From your computer:

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:80 USER@DROPLET_IP
```

## First Connection

Open [OpenClaw](http://127.0.0.1:8080/). For the first browser connection, run
the following on the Droplet to read the Gateway token in a private terminal.
Enter it in OpenClaw's **Gateway secret** field. Do not share the token.

```sh
SERVICE=$(sudo docker service ls --filter 'label=com.microstacks.vector.map=personal-assistant.microstacks.local' --filter 'label=com.microstacks.block.path=/' --filter 'label=com.microstacks.block.type=component' --format '{{.Name}}')
TASK=$(sudo docker ps --filter "label=com.docker.swarm.service.name=$SERVICE" --format '{{.ID}}')
sudo docker exec -it -u node "$TASK" openclaw gateway auth-token --show
```

When the browser requests pairing, use the matching request ID shown by
`sudo docker exec -it -u node "$TASK" openclaw devices list` and approve it
with `sudo docker exec -it -u node "$TASK" openclaw devices approve REQUEST_ID`.
Reconnect in the same browser. Pairing and provider sign-in are separate.

In **Settings > Models**, connect a provider and choose an available model in
the chat picker. See [provider setup](docs/provider-connections.md).

## Connect Calendar and Gmail

Keep the SSH tunnel open and sign in to **Composio** from **Settings > MCP**
in the OpenClaw Control UI. In a private chat, ask "Show my calendar for
tomorrow" or "Summarize my latest unread Gmail threads." Open the corresponding
Composio connection link, choose your Google account, and approve the requested
access. Then ask again. Connecting Composio does not itself connect your Gmail
or Calendar account.

Composio provides the Google OAuth app. You do not need to register one,
configure a redirect with Google, or provide an API key to the stack. The
connection belongs to this single-operator Gateway; do not share it with
untrusted users. Composio is a hosted service, and tool results can be sent to
the model provider selected for the chat.

Review the consent screen before connecting Gmail: the default [Composio Gmail
grant](https://docs.composio.dev/toolkits/gmail#scopes) gives Composio full
mailbox access. The stack only lets OpenClaw search and read mail, read events,
and check availability. It blocks sending, deleting, and creating events.
To disconnect a Google account, remove it in Composio or revoke its grant
in your Google Account.

## Tools and Automation

The agent can read and edit its own workspace and fetch public web pages.
Configure a search provider in **Settings > Search** for keyword searches.
SearXNG is optional and, when configured, uses its native HTTP search API.
Neither fetching nor search requires MCP. Shell execution, privileged tools,
and the dashboard terminal are disabled for a fresh deployment.

[n8n](http://127.0.0.1:8080/automation/) is an independent workflow editor.
Chat does not call it automatically. It stores workflows in PostgreSQL; a
workflow can use Qdrant at `http://127.0.0.1:6333`. Only connect specific
workflows to OpenClaw when needed. A restricted webhook is sufficient for
one workflow; MCP is an option for exposing tools by name.

## Update and Verify

When switching an existing deployment, run
`sudo stack kill -r personal-assistant.microstacks.local` before deploying
again. Keep all volumes. The original agent volume preserves provider
credentials and agent state, and the previous Open WebUI chat database stays
on its volume; those chats are not imported into the Control UI.

Back up the named volumes together. Losing the runtime-keys volume would
invalidate the PostgreSQL password and n8n encryption key.

Run `python3 -m unittest discover -s tests` to check the manifests. On the
Droplet, verify pairing, send a message using a connected provider, and select
a different model in a second session.
