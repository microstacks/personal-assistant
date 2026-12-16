<!-- Copyright 2026 Infranet Technologies, PBC; Author: Ashish Thakwani -->

# Provider Connections in OpenClaw

Connect the browser to the private Gateway before configuring a provider.
A fresh stack does not preselect a model. Use the native first-run Models
page, or open **Settings > Models** on an existing deployment.

- Add OpenAI, Anthropic, Gemini, or Grok through the methods offered by
  [OpenClaw's provider UI](https://docs.openclaw.ai/concepts/model-providers/control-ui-and-keys).
  Account sign-in and API keys can use different billing arrangements.
- Select a model in Chat or New Session. This changes that chat, not the
  agent's default for other sessions.
- Keep the agent volume across redeployments. It contains both provider
  credentials and the private Gateway configuration.

The Gateway uses a persistent local token and browser pairing. Access the
dashboard over the SSH tunnel described in the [README](../README.md).
Do not expose the dashboard or put the token in a URL.

Web search uses OpenClaw's [native search settings](https://docs.openclaw.ai/tools/web).
No search backend, workflow runner, or MCP server is required for provider
sign-in or ordinary chat.
