<!-- Copyright 2026 Infranet Technologies, PBC; Author: Ashish Thakwani -->

# Provider Connections in Open WebUI

Open WebUI owns the connection settings and chat model picker. OpenClaw stays
private and owns the provider credentials, model access checks, and agent
execution.

## User Flow

- In **Admin Settings > Connections**, connect a ChatGPT or Grok account by
  device sign-in, or enter an API key for OpenAI, Anthropic, Gemini, or Grok.
  Device sign-in uses account access; an API key uses API billing.
- Pick an available model in each chat. Only chat-capable models that
  OpenClaw reports as available for these four providers are listed.
- Refresh the catalog or disconnect a provider from Connections. If a
  saved chat's model is unavailable, reconnect it or choose a different
  model.

## Runtime

An adapter on the Open WebUI backend authenticates browser requests with
the existing WebUI session. In this version, only the deployment owner can
manage or use their hosted provider connection. Shared accounts and per-user
provider credentials are separate features.

The private bridge uses OpenClaw's
[provider sign-in and access checks](https://docs.openclaw.ai/concepts/model-providers/control-ui-and-keys).
For device sign-in, relay only the verification URL, user code, and status to
the owner who started the flow. Bind the pending flow to that WebUI session
and expire it with the provider challenge. Keys entered by the owner go to the
Gateway credential store and are never returned in settings responses. Never
send the Gateway bearer to the browser.

The picker uses the Gateway's available chat-model catalog,
not the Gateway's `/v1/models`, which
[returns agents](https://docs.openclaw.ai/gateway/openai-http-api#agent-first-model-contract).
On completion, the bridge verifies the selection and sets the exact model
server-side. It preserves streaming and scopes the Gateway session to the
WebUI user and chat. Only the private bridge port is declared in the Block
Stack. The privileged Gateway RPC interface listens on the agent's own
loopback and is not published.

Keep the stack on loopback with an SSH tunnel for private installations,
or use HTTPS with authenticated access. Do not publish the Gateway port.
Stack, Shell, and Overlay do not need changes for this integration.

## Build Images

From the Personal AI Assistant repo, build and publish the two images before
deploying this Block Stack from GitHub. Use a native builder for each
architecture when possible. The WebUI production frontend build needs more
than the small Sandbox VM's default memory.

```sh
docker buildx build --platform linux/amd64,linux/arm64 --push \
  -f integrations/providers/Dockerfile.agent \
  -t microstacks/personal-assistant-agent:providers-v1 integrations/providers
docker buildx build --platform linux/amd64,linux/arm64 --push \
  -f integrations/providers/Dockerfile.webui \
  -t microstacks/personal-assistant-webui:providers-v1 integrations/providers
```

## Acceptance Checks

1. Connect an existing ChatGPT account and send a streaming message through a
   model discovered for that account.
2. Connect Anthropic, select an available Claude model, and verify the chat
   uses the requested provider without changing the default for other chats.
   Repeat with a Gemini model and a Grok model.
3. Verify that disconnect and expired auth remove or block model selections,
   and that another WebUI user cannot use the owner's account or complete
   their device flow.
4. Restart the stack with its existing volumes. The account and model
   settings should persist without enabling local or unapproved models.
