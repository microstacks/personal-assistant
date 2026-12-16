// Copyright 2026 Infranet Technologies, PBC
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { test } from 'node:test';
import { availableModels, createBridge } from './bridge.mjs';
import { connectGateway } from './gateway.mjs';

const owner = 'a'.repeat(64);
const other = 'b'.repeat(64);

async function fixture(t, connect, fetchLocal) {
  const server = createBridge('test-token', { connect, fetchLocal });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => { server.close(); server.closeAllConnections(); });
  return (path, { auth = 'Bearer test-token', flowOwner = owner, method = 'GET', body } = {}) =>
    fetch(`http://127.0.0.1:${server.address().port}${path}`, {
      method,
      headers: { authorization: auth, 'x-assistant-flow-owner': flowOwner },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
}

test('connects over the pinned local Gateway protocol', async () => {
  class Socket extends EventTarget {
    constructor(url) {
      super();
      assert.equal(url, 'ws://127.0.0.1:18790');
      queueMicrotask(() => this.message({ event: 'connect.challenge' }));
    }
    message(value) {
      this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(value) }));
    }
    send(data) {
      const request = JSON.parse(data);
      assert.equal(request.type, 'req');
      if (request.method === 'connect') {
        assert.equal(request.params.minProtocol, 4);
        assert.deepEqual(request.params.client, { id: 'gateway-client', version: '1.0.0', platform: 'linux', mode: 'backend' });
        assert.equal(request.params.auth.token, 'gateway-only');
      }
      queueMicrotask(() => this.message({ type: 'res', id: request.id, ok: true, payload: request.method }));
    }
    close() { this.dispatchEvent(new Event('close')); }
  }
  const rpc = await connectGateway('gateway-only', Socket);
  assert.equal(await rpc.request('models.list', { agentId: 'main' }), 'models.list');
  rpc.close();
});

test('catalog shows only usable chat models for the four allowed providers', () => {
  const rows = ['openai', 'anthropic', 'google', 'xai', 'ollama', 'other'].map(provider =>
    ({ provider, id: 'chat', available: true, input: ['text'] }));
  rows.push({ provider: 'openai', id: 'bad', available: false });
  rows.push({ provider: 'xai', id: 'voice', available: true, input: ['audio'] });
  rows.push({ provider: 'google', id: 'blocked', available: true, manualSelectionAllowed: false });
  assert.deepEqual(availableModels(rows).map(model => model.id), ['openai/chat', 'anthropic/chat', 'google/chat', 'xai/chat']);
});

test('API keys and model choices stay behind authenticated and scoped routes', async (t) => {
  const calls = [];
  const replies = [];
  let usable = true;
  const request = await fixture(t, async () => ({
    close() {},
    async request(method, params) {
      calls.push({ method, params });
      if (method === 'models.list') return { models: [
        { provider: 'anthropic', id: 'claude', available: usable },
        { provider: 'google', id: 'gemini', available: true },
      ] };
      if (method === 'models.authLogout') usable = false;
      if (method === 'models.authStatus') return { providers: [{ provider: 'anthropic', profiles: [{ key: 'secret-never-return' }] }] };
      return {};
    },
  }), async (url, options) => {
    replies.push({ url, headers: options.headers, body: JSON.parse(options.body) });
    return new Response(options.body.includes('true') ? 'data: test\n\n' : '{"choices":[]}', { status: 200 });
  });

  assert.equal((await request('/models', { auth: 'Bearer wrong' })).status, 401);
  assert.equal((await request('/providers/openai', { method: 'PUT', flowOwner: '' })).status, 403);
  assert.equal((await request('/providers/ollama', { method: 'PUT', body: { key: 'not-valid' } })).status, 404);
  const key = await request('/providers/google', { method: 'PUT', body: { key: 'test-key-123' } });
  assert.deepEqual(await key.json(), { saved: true });
  assert.deepEqual(calls[0], { method: 'models.authSetApiKey', params: { provider: 'google', apiKey: 'test-key-123', agentId: 'main' } });
  const providers = await (await request('/providers')).text();
  assert.doesNotMatch(providers, /secret-never-return|test-key-123/);

  for (const [model, session, stream] of [['anthropic/claude', owner, true], ['google/gemini', other, false]]) {
    const completion = await request('/completion', { method: 'POST', body: {
      model, session, stream, messages: [{ role: 'user', content: 'Hello' }], user: 'spoofed',
    } });
    assert.equal(completion.status, 200);
    assert.equal(replies.at(-1).headers['x-openclaw-model'], model);
    assert.equal(replies.at(-1).body.model, 'openclaw/main');
    assert.equal(replies.at(-1).body.user, session);
    assert.match(await completion.text(), stream ? /data: test/ : /choices/);
  }
  await request('/providers/anthropic', { method: 'DELETE' });
  assert.equal((await request('/completion', { method: 'POST', body: { model: 'anthropic/claude', session: owner, messages: [] } })).status, 409);
  assert.equal(replies.length, 2);
});

for (const [provider, choice, url] of [
  ['openai', 'openai/openai', 'https://auth.openai.com/codex/device'],
  ['xai', 'xai/xai-oauth', 'https://accounts.x.ai/oauth2/device'],
]) {
  test(`${provider} device progress exposes the challenge only to the originating session`, async (t) => {
    const calls = [];
    const { promise: approval, resolve: approve } = Promise.withResolvers();
    const { promise: ready, resolve: showingCode } = Promise.withResolvers();
    const request = await fixture(t, async () => ({
      close() {},
      async request(method, params) {
        calls.push({ method, params });
        if (method === 'models.authLogin') {
          return { done: false, step: { id: 'start', type: 'note', executor: 'client' } };
        }
        if (params.answer?.stepId === 'start') {
          return { done: false, step: { id: 'code', type: 'progress', executor: 'gateway',
            externalUrl: url, deviceCode: { code: 'TEST-123' }, accessToken: 'never-send' } };
        }
        if (method === 'wizard.next') {
          showingCode();
          return approval;
        }
        return {};
      },
    }));
    const flow = await (await request(`/providers/${provider}/device`, { method: 'POST' })).json();
    await ready;
    assert.equal(calls[0].params.authChoice, choice);
    assert.equal(calls[2].params.answer, undefined);
    assert.equal((await request(`/device/${flow.id}`, { flowOwner: other })).status, 404);
    const state = await (await request(`/device/${flow.id}`)).json();
    assert.deepEqual(state, { id: flow.id, state: 'pending', challenge: { url, code: 'TEST-123' } });
    approve({ done: true, status: 'done' });
    await delay(10);
    assert.deepEqual(await (await request(`/device/${flow.id}`)).json(), { id: flow.id, state: 'connected' });
  });
}
