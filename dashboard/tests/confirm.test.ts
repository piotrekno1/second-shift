import assert from 'node:assert/strict'
import test from 'node:test'

import { isDeliberate } from '../src/utils/confirm'

test('a click or a key press confirms, the rest of a double click does not', () => {
  assert.equal(isDeliberate({ detail: 0 }), true)
  assert.equal(isDeliberate({ detail: 1 }), true)
  assert.equal(isDeliberate({ detail: 2 }), false)
  assert.equal(isDeliberate({ detail: 3 }), false)
})
