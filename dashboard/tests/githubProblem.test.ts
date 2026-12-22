import assert from 'node:assert/strict'
import test from 'node:test'

import { githubProblem } from '../src/utils/githubProblem'

test('a trip to GitHub that failed says what to do, and only in our words', () => {
  assert.equal(githubProblem(undefined), '')
  assert.match(githubProblem('needs_approval'), /must approve the App/)
  assert.equal(githubProblem('<b>made up</b>'), githubProblem('failed'))
  assert.equal(githubProblem('constructor'), githubProblem('failed'))
})
