# Copyright 2026 Infranet Technologies, PBC
"""Authenticated Open WebUI adapter for the private Personal Assistant bridge."""

import hashlib
import hmac
import os
import re
import uuid

import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, SecretStr
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from open_webui.models.users import Users
from open_webui.utils.auth import get_verified_user


router = APIRouter()
BRIDGE = 'http://127.0.0.1:18789'
PROVIDERS = {'openai', 'anthropic', 'google', 'xai'}
MODEL_PREFIX = 'assistant:'
TIMEOUT = aiohttp.ClientTimeout(total=30, connect=5)


def enabled():
    return os.environ.get('ASSISTANT_PROVIDER_BRIDGE') == 'true'


def gateway_token():
    token = os.environ.get('ASSISTANT_GATEWAY_TOKEN')
    if not token:
        raise HTTPException(503, 'The Personal Assistant Gateway is not configured')
    return token


async def is_owner(user):
    if not user or user.role != 'admin':
        return False
    owner = await Users.get_first_user()
    return owner is not None and owner.id == user.id


async def require_owner(user):
    if not await is_owner(user):
        raise HTTPException(403, 'Hosted provider access is restricted to the deployment owner')


async def settings_owner(request: Request, user=Depends(get_verified_user)):
    if not enabled():
        raise HTTPException(404, 'Provider settings are disabled')
    await require_owner(user)
    authorization = request.headers.get('authorization', '')
    if not authorization.startswith('Bearer ') or not authorization[7:].strip():
        raise HTTPException(403, 'Open provider settings in your signed-in WebUI session')
    return hmac.new(gateway_token().encode(), authorization.encode(), hashlib.sha256).hexdigest()


def headers(owner=None):
    values = {'Authorization': f'Bearer {gateway_token()}'}
    if owner:
        values['X-Assistant-Flow-Owner'] = owner
    return values


async def response_error(response):
    messages = {
        400: 'The provider rejected this request',
        404: 'This provider sign-in is no longer active',
        409: 'The provider or model is unavailable, or another sign-in is in progress',
        429: 'The selected provider is rate limiting requests',
    }
    status = response.status if response.status in messages else 503
    raise HTTPException(status, messages.get(status, 'OpenClaw could not complete this request'))


async def bridge_request(method, path, *, owner=None, data=None):
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as client:
            async with client.request(method, BRIDGE + path, headers=headers(owner), json=data,
                                      allow_redirects=False) as response:
                if response.status >= 300:
                    await response_error(response)
                return await response.json()
    except (aiohttp.ClientError, TimeoutError):
        raise HTTPException(503, 'OpenClaw is unavailable') from None


def provider_path(provider):
    if provider not in PROVIDERS:
        raise HTTPException(404, 'Unsupported provider')
    return f'/providers/{provider}'


def device_path(flow):
    if not re.fullmatch(r'[a-f0-9-]{36}', flow):
        raise HTTPException(404, 'Unknown sign-in')
    return f'/device/{flow}'


class KeyInput(BaseModel):
    key: SecretStr


@router.get('/providers')
async def list_providers(owner=Depends(settings_owner)):
    return await bridge_request('GET', '/providers', owner=owner)


@router.post('/refresh')
async def refresh_providers(owner=Depends(settings_owner)):
    await bridge_request('GET', '/models?refresh=1', owner=owner)
    return await bridge_request('GET', '/providers', owner=owner)


@router.put('/providers/{provider}')
async def connect_key(provider: str, form: KeyInput, owner=Depends(settings_owner)):
    key = form.key.get_secret_value().strip()
    if not 8 <= len(key) <= 4096 or any(char.isspace() for char in key):
        raise HTTPException(400, 'Enter a valid provider API key')
    return await bridge_request('PUT', provider_path(provider), owner=owner, data={'key': key})


@router.delete('/providers/{provider}')
async def disconnect(provider: str, owner=Depends(settings_owner)):
    return await bridge_request('DELETE', provider_path(provider), owner=owner)


@router.post('/providers/{provider}/device')
async def start_device(provider: str, owner=Depends(settings_owner)):
    return await bridge_request('POST', provider_path(provider) + '/device', owner=owner)


@router.get('/device/{flow}')
async def device_status(flow: str, owner=Depends(settings_owner)):
    return await bridge_request('GET', device_path(flow), owner=owner)


@router.delete('/device/{flow}')
async def cancel_device(flow: str, owner=Depends(settings_owner)):
    return await bridge_request('DELETE', device_path(flow), owner=owner)


async def base_models():
    try:
        rows = await bridge_request('GET', '/models')
    except HTTPException:
        # An unconfigured or starting Gateway must not prevent opening Settings.
        return []
    return [
        {'id': MODEL_PREFIX + row['id'], 'name': row['name'], 'object': 'model',
         'created': 0, 'owned_by': 'assistant', 'connection_type': 'external',
         'tags': [{'name': row['provider']}]}
        for row in rows
    ]


async def complete(form_data, user):
    await require_owner(user)
    model = form_data.get('model', '')
    if not model.startswith(MODEL_PREFIX):
        raise HTTPException(400, 'Choose a connected provider model')
    # WebUI supplies the verified chat metadata. Never forward browser headers,
    # a gateway session key, a user field, or a model override from the browser.
    metadata = form_data.get('metadata') or {}
    chat = metadata.get('chat_id') or uuid.uuid4().hex
    session = hmac.new(gateway_token().encode(), f'{user.id}\n{chat}'.encode(), hashlib.sha256).hexdigest()
    payload = {'model': model.removeprefix(MODEL_PREFIX), 'session': session,
               'messages': form_data.get('messages', []), 'stream': form_data.get('stream') is True}
    client = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, connect=5))
    streaming = False
    try:
        response = await client.post(BRIDGE + '/completion', headers=headers(), json=payload, allow_redirects=False)
        if response.status != 200:
            await response_error(response)
        if payload['stream']:
            streaming = True

            async def events():
                try:
                    async for chunk in response.content.iter_any():
                        yield chunk
                finally:
                    await client.close()

            return StreamingResponse(events(), media_type='text/event-stream', background=BackgroundTask(client.close))
        return await response.json()
    except (aiohttp.ClientError, TimeoutError):
        raise HTTPException(503, 'OpenClaw is unavailable') from None
    finally:
        if not streaming:
            await client.close()
