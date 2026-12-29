import assert from 'node:assert/strict'
import test from 'node:test'

import { randomKey } from '../src/utils/ids'

test('a random key works without crypto.randomUUID, as over plain HTTP', (t) => {
  t.mock.method(crypto, 'randomUUID', () => {
    throw new TypeError('crypto.randomUUID is not a function')
  })
  const keys = Array.from({ length: 100 }, randomKey)
  for (const key of keys) assert.match(key, /^[0-9a-f]{32}$/)
  assert.equal(new Set(keys).size, keys.length)
})
