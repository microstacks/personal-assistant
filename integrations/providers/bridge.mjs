// Copyright 2026 Infranet Technologies, PBC
import { spawn } from 'node:child_process';
import { randomUUID, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { pathToFileURL } from 'node:url';
import { connectGateway, gatewayPort } from './gateway.mjs';

const providers = new Map([
  ['openai', { name: 'OpenAI', choice: 'openai/openai', hosts: ['auth.openai.com'] }],
  ['anthropic', { name: 'Anthropic' }],
  ['google', { name: 'Gemini' }],
  ['xai', { name: 'Grok', choice: 'xai/xai-oauth', hosts: ['accounts.x.ai', 'auth.x.ai'] }],
]);
const modelRef = /^[a-z]+\/[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$/;
const ownerRef = /^[a-f0-9]{64}$/;
const flowLifetime = 15 * 60 * 1000;
const agentId = 'main';

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function reply(res, status, value) {
  res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
  res.end(JSON.stringify(value));
}

function tokenMatches(actual, expected) {
  const given = Buffer.from(actual ?? '');
  const wanted = Buffer.from(`Bearer ${expected}`);
  return given.length === wanted.length && timingSafeEqual(given, wanted);
}

async function jsonBody(req, max = 8192) {
  let length = 0;
  const parts = [];
  for await (const part of req) {
    length += part.length;
    if (length > max) throw new HttpError(413, 'Request is too large');
    parts.push(part);
  }
  try {
    const body = JSON.parse(Buffer.concat(parts).toString());
    if (body && typeof body === 'object' && !Array.isArray(body)) return body;
  } catch {
    // Do not include request fragments in errors; these can contain keys.
  }
  throw new HttpError(400, 'Expected a JSON object');
}

export function availableModels(rows) {
  const result = new Map();
  for (const row of rows ?? []) {
    const provider = providers.get(row.provider);
    if (!provider || row.available !== true || row.manualSelectionAllowed === false) continue;
    if (row.input && !row.input.includes('text')) continue;
    if (typeof row.id !== 'string') continue;
    const id = row.id.startsWith(`${row.provider}/`) ? row.id : `${row.provider}/${row.id}`;
    if (modelRef.test(id)) result.set(id, { id, name: `${provider.name} ${row.name ?? row.id}`, provider: row.provider });
  }
  return [...result.values()];
}

function deviceChallenge(step, provider) {
  if (!step?.deviceCode?.code || !step.externalUrl) return undefined;
  let url;
  try { url = new URL(step.externalUrl); } catch { return undefined; }
  if (url.protocol !== 'https:' || url.username || url.password || !provider.hosts?.includes(url.host)) return undefined;
  const code = step.deviceCode.code;
  if (typeof code !== 'string' || !/^[A-Za-z0-9-]{3,40}$/.test(code)) return undefined;
  return { url: url.href, code, expiresInMinutes: step.deviceCode.expiresInMinutes };
}

export function createBridge(token, { connect = connectGateway, fetchLocal = fetch } = {}) {
  if (!token) throw new Error('OPENCLAW_GATEWAY_TOKEN is required');
  let cached;
  let flow;
  let mutation = false;

  async function rpc(method, params) {
    const client = await connect(token);
    try { return await client.request(method, { ...params, agentId }); }
    finally { client.close(); }
  }

  async function catalog(refresh = false) {
    if (!refresh && cached && cached.until > Date.now()) return cached.models;
    const result = await rpc('models.list', { refresh });
    const models = availableModels(result.models);
    cached = { models, until: Date.now() + 5000 };
    return models;
  }

  async function changeCredentials(callback) {
    if (mutation || flow?.state === 'pending') throw new HttpError(409, 'Another provider operation is in progress');
    mutation = true;
    try { await callback(); }
    finally { mutation = false; cached = undefined; }
  }

  async function runDevice(current, provider) {
    try {
      current.client = await connect(token);
      if (current.state !== 'pending') return;
      let status = await current.client.request('models.authLogin', {
        agentId, sessionId: current.id, authChoice: provider.choice,
      });
      while (current.state === 'pending' && !status.done) {
        const step = status.step;
        if (step && !['progress', 'note'].includes(step.type)) {
          throw new Error('Provider requires a different sign-in method');
        }
        if (step) current.challenge = deviceChallenge(step, provider);
        status = await current.client.request('wizard.next', {
          sessionId: current.id,
          ...(step?.executor === 'client' ? { answer: { stepId: step.id } } : {}),
        }, flowLifetime);
      }
      if (current.state === 'pending') current.state = status.status === 'done' ? 'connected' : 'failed';
    } catch {
      if (current.state === 'pending') current.state = 'failed';
    } finally {
      if (current.state !== 'connected') await cancelUpstream(current);
      current.challenge = undefined;
      current.client?.close();
      clearTimeout(current.timer);
      cached = undefined;
    }
  }

  async function cancelUpstream(current) {
    if (!current.client) return;
    try { await current.client.request('wizard.cancel', { sessionId: current.id }, 1500); } catch { /* expired */ }
  }

  function cancel(current) {
    current.state = 'cancelled';
    current.challenge = undefined;
    void cancelUpstream(current).finally(() => current.client?.close());
  }

  async function chat(req, res) {
    const { model, session, messages, stream } = await jsonBody(req, 4 * 1024 * 1024);
    if (!modelRef.test(model ?? '') || !ownerRef.test(session ?? '') || !Array.isArray(messages)) {
      throw new HttpError(400, 'Expected a selected hosted model and chat messages');
    }
    if (!(await catalog()).some((row) => row.id === model)) {
      throw new HttpError(409, 'This model is no longer available. Reconnect the provider or choose another model.');
    }
    const controller = new AbortController();
    res.once('close', () => controller.abort());
    const response = await fetchLocal(`http://127.0.0.1:${gatewayPort}/v1/chat/completions`, {
      method: 'POST', redirect: 'error', signal: controller.signal,
      headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json', 'x-openclaw-model': model },
      body: JSON.stringify({ model: 'openclaw/main', user: session, messages, stream: stream === true }),
    });
    if (!response.ok || !response.body) {
      await response.body?.cancel();
      throw new HttpError(response.status === 429 ? 429 : 502, 'The selected provider could not answer the chat');
    }
    res.writeHead(200, {
      'content-type': stream ? 'text/event-stream' : 'application/json',
      'cache-control': 'no-store',
    });
    await pipeline(Readable.fromWeb(response.body), res);
  }

  return createServer(async (req, res) => {
    try {
      if (!tokenMatches(req.headers.authorization, token)) throw new HttpError(401, 'Unauthorized');
      const url = new URL(req.url, 'http://bridge');
      if (req.method === 'POST' && url.pathname === '/completion') return await chat(req, res);
      if (req.method === 'GET' && url.pathname === '/models') {
        return reply(res, 200, await catalog(url.searchParams.get('refresh') === '1'));
      }
      if (req.method === 'GET' && url.pathname === '/providers') {
        const models = await catalog();
        const { providers: status } = await rpc('models.authStatus', {});
        return reply(res, 200, [...providers].map(([id, provider]) => {
          const saved = status?.find((item) => item.provider === id);
          const count = models.filter((row) => row.provider === id).length;
          return {
            id, name: provider.name, device: !!provider.choice, models: count,
            status: count ? 'ready' : saved?.profiles?.length ? 'needs-attention' : 'disconnected',
          };
        }));
      }
      const owner = req.headers['x-assistant-flow-owner'];
      if (!ownerRef.test(owner ?? '')) throw new HttpError(403, 'Missing WebUI session');
      const target = url.pathname.match(/^\/providers\/([a-z]+)(\/device)?$/);
      if (target && providers.has(target[1])) {
        const provider = target[1];
        if (req.method === 'PUT' && !target[2]) {
          const { key } = await jsonBody(req);
          if (typeof key !== 'string' || !/^\S{8,4096}$/.test(key)) throw new HttpError(400, 'Enter a valid API key');
          await changeCredentials(() => rpc('models.authSetApiKey', { provider, apiKey: key }));
          return reply(res, 200, { saved: true });
        }
        if (req.method === 'DELETE' && !target[2]) {
          await changeCredentials(() => rpc('models.authLogout', { provider }));
          return reply(res, 200, { disconnected: true });
        }
        if (req.method === 'POST' && target[2] && providers.get(provider).choice) {
          if (mutation || flow?.state === 'pending') throw new HttpError(409, 'Another provider operation is in progress');
          const next = { owner, id: randomUUID(), state: 'pending' };
          next.timer = setTimeout(() => cancel(next), flowLifetime);
          flow = next;
          void runDevice(next, providers.get(provider));
          return reply(res, 202, { id: next.id, state: next.state });
        }
      }
      if (flow && url.pathname === `/device/${flow.id}` && flow.owner === owner) {
        if (req.method === 'DELETE' && flow.state === 'pending') cancel(flow);
        if (req.method === 'GET' || req.method === 'DELETE') {
          return reply(res, 200, { id: flow.id, state: flow.state, challenge: flow.challenge });
        }
      }
      throw new HttpError(404, 'Provider operation not found');
    } catch (error) {
      if (res.headersSent) return res.destroy();
      reply(res, error.status ?? 503, { error: error.status ? error.message : 'OpenClaw could not complete this request' });
    }
  });
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const bridge = createBridge(process.env.OPENCLAW_GATEWAY_TOKEN);
  const gateway = spawn(process.execPath, ['/app/openclaw.mjs', 'gateway', '--bind', 'loopback', '--port', String(gatewayPort)], { stdio: 'inherit' });
  bridge.listen(18789, '0.0.0.0');
  bridge.on('error', () => gateway.kill('SIGTERM'));
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => {
    bridge.close();
    gateway.kill(signal);
  });
  gateway.on('error', () => process.exit(1));
  gateway.on('exit', (code, signal) => process.exit(code ?? (signal === 'SIGTERM' ? 0 : 1)));
}
