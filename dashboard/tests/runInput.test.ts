import assert from 'node:assert/strict'
import test from 'node:test'

import { splitRunInput } from '../src/utils/runInput'

const INPUT = [
  '# Input for run #7',
  '',
  'Job `review` at commit `abc123`.',
  '',
  '## System instructions',
  '',
  'Rules.',
  '',
  '## Task',
  '',
  'Review the week.',
  '',
  '## Trigger payload',
  '',
  '{}',
  '',
  '## Skill: `.agents/skills/review/SKILL.md`',
  '',
  '# Review',
  '## Task',
  'The skill has its own Task heading.',
].join('\n')

test('puts the task first and folds the fixed parts', () => {
  const input = splitRunInput(INPUT)!
  assert.equal(input.summary, 'Job `review` at commit `abc123`.')
  assert.deepEqual(
    input.sections.map((section) => [section.title, section.open]),
    [
      ['Task', true],
      ['Trigger payload', true],
      ['System instructions', false],
      ['Skill: .agents/skills/review/SKILL.md', false],
    ],
  )
  assert.equal(input.sections[0]!.body, 'Review the week.')
})

test('keeps the skill whole, its own headings included', () => {
  const skill = splitRunInput(INPUT)!.sections[3]!
  assert.equal(skill.body, '# Review\n## Task\nThe skill has its own Task heading.')
})

test('returns null for a file without SecondShift headings', () => {
  assert.equal(splitRunInput('# Something else\n\nText.'), null)
})
