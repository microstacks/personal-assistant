# Copyright 2026 Infranet Technologies, PBC
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient


OWNER = SimpleNamespace(id='owner', role='admin')
USERS = {'session-one': OWNER, 'session-two': OWNER,
         'other-admin': SimpleNamespace(id='other', role='admin')}


async def verified_user(request: Request):
    token = request.headers.get('authorization', '').removeprefix('Bearer ')
    if token not in USERS:
        raise HTTPException(401)
    return USERS[token]


with patch.dict(sys.modules, {
    'open_webui.models.users': SimpleNamespace(Users=SimpleNamespace(get_first_user=AsyncMock(return_value=OWNER))),
    'open_webui.utils.auth': SimpleNamespace(get_verified_user=verified_user),
}):
    import webui


class ProviderSettings(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'ASSISTANT_PROVIDER_BRIDGE': 'true', 'ASSISTANT_GATEWAY_TOKEN': 'gateway-token'})
        env.start()
        self.addCleanup(env.stop)
        app = FastAPI()
        app.include_router(webui.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.auth = {'Authorization': 'Bearer session-one'}

    def test_only_owner_can_connect_supported_provider(self):
        with patch.object(webui, 'bridge_request', new=AsyncMock(return_value={'saved': True})) as bridge:
            self.assertEqual(self.client.get('/providers').status_code, 401)
            self.assertEqual(self.client.get('/providers', headers={'Authorization': 'Bearer other-admin'}).status_code, 403)
            self.assertEqual(self.client.put('/providers/ollama', headers=self.auth, json={'key': 'example-key'}).status_code, 404)
            bridge.assert_not_awaited()
            response = self.client.put('/providers/google', headers=self.auth, json={'key': 'example-key'})
            self.assertEqual(response.json(), {'saved': True})
            self.assertEqual(bridge.call_args.args, ('PUT', '/providers/google'))
            self.assertRegex(bridge.call_args.kwargs['owner'], r'^[a-f0-9]{64}$')

    def test_oauth_flow_uses_webui_session_not_a_browser_supplied_identity(self):
        flow = 'd6600bf9-1905-4e17-bfe3-fec57b5976c3'
        with patch.object(webui, 'bridge_request', new=AsyncMock(return_value={'id': flow})) as bridge:
            self.assertEqual(self.client.post('/providers/openai/device', headers=self.auth).status_code, 200)
            owner = bridge.call_args.kwargs['owner']
            self.client.get(f'/device/{flow}', headers={**self.auth, 'X-Assistant-Flow-Owner': 'injected'})
            self.assertEqual(owner, bridge.call_args.kwargs['owner'])
            self.client.get(f'/device/{flow}', headers={'Authorization': 'Bearer session-two'})
            self.assertNotEqual(owner, bridge.call_args.kwargs['owner'])


class ProviderCompletion(unittest.IsolatedAsyncioTestCase):
    async def test_only_selected_model_and_stable_chat_identity_are_forwarded(self):
        with patch.dict(os.environ, {'ASSISTANT_GATEWAY_TOKEN': 'gateway-token'}), \
                patch.object(webui.aiohttp, 'ClientSession') as session:
            client = session.return_value
            response = SimpleNamespace(status=200, json=AsyncMock(return_value={'choices': []}))
            client.post = AsyncMock(return_value=response)
            client.close = AsyncMock()
            form = {'model': 'assistant:anthropic/claude', 'metadata': {'chat_id': 'chat-one'},
                    'messages': [{'role': 'user', 'content': 'Hello'}], 'user': 'injected'}
            self.assertEqual(await webui.complete(form, OWNER), {'choices': []})
            first = client.post.call_args.kwargs['json']
            self.assertEqual(first['model'], 'anthropic/claude')
            self.assertEqual(first['messages'], form['messages'])
            self.assertNotIn('user', first)
            await webui.complete({**form, 'model': 'assistant:google/gemini'}, OWNER)
            other_model = client.post.call_args.kwargs['json']
            self.assertEqual(first['session'], other_model['session'])
            self.assertEqual(other_model['model'], 'google/gemini')
            await webui.complete({**form, 'metadata': {'chat_id': 'chat-two'}}, OWNER)
            self.assertNotEqual(first['session'], client.post.call_args.kwargs['json']['session'])
            with self.assertRaises(HTTPException) as denied:
                await webui.complete(form, USERS['other-admin'])
            self.assertEqual(denied.exception.status_code, 403)


if __name__ == '__main__':
    unittest.main()
