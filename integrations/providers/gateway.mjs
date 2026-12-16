// Copyright 2026 Infranet Technologies, PBC
import { randomUUID } from 'node:crypto';

export const gatewayPort = 18790;
const deadline = 15000;

// Only the loopback backend can make privileged Gateway RPCs.
export async function connectGateway(token, WebSocketClient = WebSocket) {
  const socket = new WebSocketClient(`ws://127.0.0.1:${gatewayPort}`);
  const pending = new Map();
  let challenged = false;

  const request = (method, params, timeout = deadline) => new Promise((resolve, reject) => {
    const id = randomUUID();
    const settle = (callback, value) => {
      clearTimeout(timer);
      pending.delete(id);
      callback(value);
    };
    const timer = setTimeout(() => settle(reject, new Error('Gateway timed out')), timeout);
    pending.set(id, (reply) => {
      if (reply?.ok) settle(resolve, reply.payload);
      else settle(reject, new Error('Gateway rejected the request'));
    });
    try {
      socket.send(JSON.stringify({ type: 'req', id, method, params }));
    } catch (error) {
      settle(reject, error);
    }
  });

  let timer;
  try {
    await new Promise((resolve, reject) => {
      const fail = () => reject(new Error('Gateway connection failed'));
      timer = setTimeout(fail, deadline);
      socket.addEventListener('close', () => {
        fail();
        for (const finish of pending.values()) finish();
      });
      socket.addEventListener('error', fail);
      socket.addEventListener('message', (event) => {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          return;
        }
        if (!challenged && message.event === 'connect.challenge') {
          challenged = true;
          request('connect', {
            minProtocol: 4,
            maxProtocol: 4,
            client: { id: 'gateway-client', version: '1.0.0', platform: 'linux', mode: 'backend' },
            role: 'operator',
            scopes: ['operator.admin', 'operator.read', 'operator.write'],
            auth: { token },
          }).then(resolve, reject);
        } else if (message.type === 'res') {
          pending.get(message.id)?.(message);
        }
      });
    });
    return { request, close: () => socket.close() };
  } catch (error) {
    socket.close();
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
