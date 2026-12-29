import assert from 'node:assert/strict'
import test, { afterEach } from 'node:test'

import { copyText } from '../src/utils/clipboard'

const originals = ['navigator', 'document'].map(
  (name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)] as const,
)

function setGlobal(name: string, value: unknown): void {
  Object.defineProperty(globalThis, name, { value, configurable: true })
}

afterEach(() => {
  for (const [name, descriptor] of originals) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor)
    else Reflect.deleteProperty(globalThis, name)
  }
})

// A page whose copy command answers `works`, and what happened on it.
function fakePage(works: boolean | Error): { host: HTMLElement; log: string[] } {
  const log: string[] = []
  const field = {
    value: '',
    style: {},
    focus: () => log.push('focus field'),
    select: () => log.push(`select ${field.value}`),
    remove: () => log.push('remove field'),
  }
  setGlobal('document', {
    body: {},
    activeElement: { focus: () => log.push('focus button') },
    createElement: () => field,
    execCommand: () => {
      if (works instanceof Error) throw works
      return works
    },
  })
  return { host: { append: () => log.push('add field') } as unknown as HTMLElement, log }
}

test('the clipboard is used when the browser offers it', async () => {
  const written: string[] = []
  const { host, log } = fakePage(false)
  setGlobal('navigator', { clipboard: { writeText: async (text: string) => written.push(text) } })
  assert.equal(await copyText('hello', host), true)
  assert.deepEqual(written, ['hello'])
  assert.deepEqual(log, [])
})

test('over plain HTTP the copy command is used and focus goes back', async () => {
  const { host, log } = fakePage(true)
  setGlobal('navigator', {})
  assert.equal(await copyText('hello', host), true)
  assert.deepEqual(log, [
    'add field',
    'focus field',
    'select hello',
    'remove field',
    'focus button',
  ])
})

test('a refused copy is reported and leaves nothing behind', async () => {
  for (const refusal of [false, new Error('refused')]) {
    const { host, log } = fakePage(refusal)
    setGlobal('navigator', {
      clipboard: { writeText: () => Promise.reject(new Error('not allowed')) },
    })
    assert.equal(await copyText('hello', host), false)
    assert.deepEqual(log.slice(-2), ['remove field', 'focus button'])
  }
})

test('a late refusal does not copy over something newer', async () => {
  const { host, log } = fakePage(true)
  let refuse = (): void => {}
  setGlobal('navigator', {
    clipboard: {
      writeText: () =>
        new Promise((_, reject) => {
          refuse = () => reject(new Error('not allowed'))
        }),
    },
  })
  let current = true
  const copying = copyText('old', host, () => current)
  current = false
  refuse()
  assert.equal(await copying, false)
  assert.deepEqual(log, [])
})

test('a late refusal does not copy over what another button copied', async () => {
  const { host, log } = fakePage(true)
  const answers: { accept: () => void; refuse: () => void }[] = []
  setGlobal('navigator', {
    clipboard: {
      writeText: () =>
        new Promise<void>((accept, reject) => {
          answers.push({ accept, refuse: () => reject(new Error('not allowed')) })
        }),
    },
  })
  const secret = copyText('secret', host)
  const url = copyText('url', host)
  answers[1].accept()
  assert.equal(await url, true)
  answers[0].refuse()
  assert.equal(await secret, false)
  assert.deepEqual(log, [])
})
