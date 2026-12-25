import assert from 'node:assert/strict'
import test from 'node:test'

import { requestJson } from '../src/requestJson.js'

test('returns JSON and forwards the request options', async (t) => {
  const url = 'https://ets.example/api/v1/events'
  const options = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-ETS-Workspace': 'demo' },
    body: JSON.stringify({ event_id: 'evt_demo' }),
  }
  const payload = { event_id: 'evt_demo' }
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => Response.json(payload))

  assert.deepEqual(await requestJson(url, options), payload)
  assert.equal(fetchMock.mock.callCount(), 1)
  assert.deepEqual(fetchMock.mock.calls[0].arguments, [url, options])
})

test('returns null for an empty successful response', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 204 }))

  assert.equal(await requestJson('https://ets.example/ready'), null)
})

test('surfaces a structured API error', async (t) => {
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ error: { message: 'Workspace is required' } }, { status: 400 }),
  )

  await assert.rejects(requestJson('https://ets.example/api/v1/events'), {
    message: 'Workspace is required',
  })
})

test('falls back to the HTTP status for an empty error response', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 503 }))

  await assert.rejects(requestJson('https://ets.example/ready'), {
    message: 'Request failed: 503',
  })
})
