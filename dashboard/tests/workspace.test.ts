import assert from 'node:assert/strict'
import test from 'node:test'

import { api } from '../src/services/api'
import { runFileUrl, savedFileUrl } from '../src/services/runs'
import {
  setCurrentWorkspace,
  withWorkspace,
  workspacePage,
  workspacePath,
  WORKSPACE_HEADER,
} from '../src/services/workspace'
import { useAppStore } from '../src/stores/app'
import { requestPath } from './fetch'
import { freshPinia } from './pinia'

function inWorkspace(slug: string | null, check: () => Promise<void> | void): Promise<void> {
  setCurrentWorkspace(slug)
  return Promise.resolve(check()).finally(() => setCurrentWorkspace(null))
}

test('a workspace page is addressed under its workspace', () =>
  inWorkspace('acme', () => {
    assert.equal(workspacePath('/'), '/w/acme/')
    assert.equal(workspacePath('/runs/12'), '/w/acme/runs/12')
    assert.equal(workspacePath('/jobs', 'other team'), '/w/other%20team/jobs')
  }))

test('without a workspace a page keeps its path, for the router to open', () => {
  assert.equal(workspacePath('/runs/12'), '/runs/12')
})

test('the page is read back from its address', () => {
  assert.equal(workspacePage('/w/acme/runs/12'), '/runs/12')
  assert.equal(workspacePage('/w/acme/'), '/')
  assert.equal(workspacePage('/w/acme'), '/')
  assert.equal(workspacePage('/explore'), '/explore')
})

test('links the browser opens itself name the workspace in the URL', () =>
  inWorkspace('acme', () => {
    assert.equal(
      runFileUrl(3, 'output', true),
      '/api/runs/3/files/output?download=true&workspace=acme',
    )
    assert.equal(savedFileUrl(3, 'a b.csv'), '/api/runs/3/saved-files/a%20b.csv?workspace=acme')
    assert.equal(withWorkspace('/github/connect/'), '/github/connect/?workspace=acme')
  }))

test('each request names the tab’s workspace', async () => {
  const originalFetch = globalThis.fetch
  const sent: (string | null)[] = []
  globalThis.fetch = async (input: RequestInfo | URL) => {
    sent.push((input as Request).headers.get(WORKSPACE_HEADER))
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })
  }
  try {
    await api.GET('/api/settings')
    await inWorkspace('acme', async () => {
      await api.GET('/api/settings')
    })
    assert.deepEqual(sent, [null, 'acme'])
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('a tab opened outside a workspace keeps the one it started in', async () => {
  const originalFetch = globalThis.fetch
  const sent = new Map<string, string | null>()
  globalThis.fetch = async (input: RequestInfo | URL) => {
    const path = requestPath(input)
    sent.set(path, (input as Request).headers.get(WORKSPACE_HEADER))
    const body = path === '/api/me' ? { workspace_slug: 'acme' } : []
    return Response.json(body)
  }
  try {
    await inWorkspace(null, async () => {
      freshPinia()
      await useAppStore().initialize()
    })
    assert.equal(sent.get('/api/me'), null)
    assert.equal(sent.get('/api/jobs'), 'acme')
  } finally {
    globalThis.fetch = originalFetch
  }
})
