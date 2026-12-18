import assert from 'node:assert/strict'
import test from 'node:test'

import { api, AuthenticationRequired, data } from '../src/services/api'

const getSettings = () => data(api.GET('/api/settings'))

function mockResponse(status: number, body: unknown): void {
  globalThis.fetch = async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
}

test('a refused request surfaces API error details', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(422, { detail: 'The path is not a directory.' })
  try {
    await assert.rejects(getSettings(), {
      message: 'The path is not a directory.',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('a refused request keeps authorization details on a forbidden response', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(403, { detail: 'You do not have permission to add local repositories.' })
  try {
    await assert.rejects(
      getSettings(),
      (error) =>
        error instanceof Error &&
        !(error instanceof AuthenticationRequired) &&
        error.message === 'You do not have permission to add local repositories.',
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('a refused request turns field validation errors into sentences', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(422, {
    detail: [
      {
        loc: ['body', 'payload', 'display_name'],
        msg: 'String should have at most 200 characters',
      },
      { loc: ['body', 'payload', 'max_runs'], msg: 'Input should be greater than 0' },
      { loc: ['query', 'q'], msg: 'String should have at most 200 characters' },
    ],
  })
  try {
    await assert.rejects(getSettings(), {
      message:
        'Display name should have at most 200 characters. Max runs should be greater than 0. The search should have at most 200 characters.',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('a refused request explains a missing item instead of echoing Not Found', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(404, { detail: 'Not Found: No Job matches the given query.' })
  try {
    await assert.rejects(getSettings(), {
      message: 'This was not found. It may have been removed, or the link is wrong.',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('the typed client turns a refused request into words to show', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(404, { detail: 'Not Found: No Job matches the given query.' })
  try {
    await assert.rejects(data(api.GET('/api/jobs/{job_id}', { params: { path: { job_id: 9 } } })), {
      message: 'This was not found. It may have been removed, or the link is wrong.',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('the typed client asks for sign-in on a 401', async () => {
  const originalFetch = globalThis.fetch
  mockResponse(401, { detail: 'Unauthorized' })
  try {
    await assert.rejects(data(api.GET('/api/jobs')), AuthenticationRequired)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('the typed client sends the CSRF token with changes and returns the body', async () => {
  const originalFetch = globalThis.fetch
  const originalDocument = globalThis.document
  Object.defineProperty(globalThis, 'document', {
    value: { cookie: 'sessionid=s; csrftoken=abc' },
    configurable: true,
  })
  const requests: Request[] = []
  globalThis.fetch = async (request) => {
    requests.push(request as Request)
    return Response.json({ id: 3, enabled: false })
  }
  try {
    const job = await data(
      api.POST('/api/jobs/{job_id}/enabled', {
        params: { path: { job_id: 3 } },
        body: { enabled: false },
      }),
    )
    assert.equal(job.id, 3)
    assert.equal(new URL(requests[0]!.url).pathname, '/api/jobs/3/enabled')
    assert.equal(requests[0]!.headers.get('X-CSRFToken'), 'abc')
    assert.deepEqual(await requests[0]!.json(), { enabled: false })
  } finally {
    globalThis.fetch = originalFetch
    Object.defineProperty(globalThis, 'document', { value: originalDocument, configurable: true })
  }
})
