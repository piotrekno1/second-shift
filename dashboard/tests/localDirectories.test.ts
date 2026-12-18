import assert from 'node:assert/strict'
import test from 'node:test'
import { settled } from './fetch'
import { freshPinia } from './pinia'
import { useLocalDirectoriesStore } from '../src/stores/localDirectories'

const listing = { path: '/projects', parent: '/', directories: [] }

test('closing the picker ignores an outstanding directory response', async () => {
  freshPinia()
  const store = useLocalDirectoriesStore()
  const originalFetch = globalThis.fetch
  let finish!: (response: Response) => void
  globalThis.fetch = () =>
    new Promise((resolve) => {
      finish = resolve
    })
  try {
    const pending = store.load('/projects')
    assert.equal(store.loading, true)
    await settled()
    store.reset()
    finish(Response.json(listing))
    await pending
    assert.equal(store.listing, null)
    assert.equal(store.loading, false)
    assert.equal(store.error, null)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('a newer navigation wins when responses arrive out of order', async () => {
  freshPinia()
  const store = useLocalDirectoriesStore()
  const originalFetch = globalThis.fetch
  const responses: ((response: Response) => void)[] = []
  globalThis.fetch = () =>
    new Promise((resolve) => {
      responses.push(resolve)
    })
  try {
    const first = store.load('/old')
    const second = store.load('/projects')
    await settled()
    responses[1]!(Response.json(listing))
    await second
    responses[0]!(Response.json({ ...listing, path: '/old' }))
    await first
    assert.equal(store.listing?.path, '/projects')
    assert.equal(store.loading, false)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('failed navigation preserves the last folder and allows recovery', async () => {
  freshPinia()
  const store = useLocalDirectoriesStore()
  const originalFetch = globalThis.fetch
  try {
    globalThis.fetch = async () => Response.json(listing)
    await store.load('/projects')
    globalThis.fetch = async () =>
      Response.json({ detail: 'Unable to read /projects/private.' }, { status: 422 })
    await store.load('/projects/private')
    assert.equal(store.listing?.path, '/projects')
    assert.equal(store.listing?.parent, '/')
    assert.equal(store.error, 'Unable to read /projects/private.')
    assert.equal(store.loading, false)

    globalThis.fetch = async () => Response.json({ ...listing, path: '/' })
    await store.load('/')
    assert.equal(store.listing?.path, '/')
    assert.equal(store.error, null)
  } finally {
    globalThis.fetch = originalFetch
  }
})
