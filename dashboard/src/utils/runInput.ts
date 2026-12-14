// The stored agent input is one markdown file. SecondShift writes its
// top-level headings, and the skill comes last with headings of its own.

export interface InputSection {
  title: string
  body: string
  /** Open by default. The parts that change from run to run are open. */
  open: boolean
}

export interface RunInput {
  /** The line naming the job and commit, under the file's title. */
  summary: string
  sections: InputSection[]
}

const SECTIONS: { heading: RegExp; title: (match: RegExpMatchArray) => string; open: boolean }[] = [
  { heading: /^## Task$/, title: () => 'Task', open: true },
  { heading: /^## Trigger payload$/, title: () => 'Trigger payload', open: true },
  { heading: /^## System instructions$/, title: () => 'System instructions', open: false },
  { heading: /^## Skill: `(.+)`$/, title: (match) => `Skill: ${match[1]}`, open: false },
]
// The skill's own headings stay inside it.
const LAST = '## Skill: '

/** Split the input into the parts SecondShift wrote, task first. Null if it has none. */
export function splitRunInput(text: string): RunInput | null {
  const lines = text.split('\n')
  const found: { index: number; line: number; title: string }[] = []
  for (const [line, content] of lines.entries()) {
    const index = SECTIONS.findIndex(
      (section, position) =>
        !found.some((item) => item.index === position) && section.heading.test(content),
    )
    if (index === -1) continue
    const section = SECTIONS[index]!
    found.push({ index, line, title: section.title(content.match(section.heading)!) })
    if (content.startsWith(LAST)) break
  }
  if (!found.length) return null
  const summary = lines
    .slice(0, found[0]!.line)
    .filter((line) => !line.startsWith('# '))
    .join('\n')
    .trim()
  const sections = found.map((item, position) => ({
    index: item.index,
    title: item.title,
    body: lines
      .slice(item.line + 1, found[position + 1]?.line ?? lines.length)
      .join('\n')
      .trim(),
    open: SECTIONS[item.index]!.open,
  }))
  sections.sort((first, second) => first.index - second.index)
  return { summary, sections: sections.map(({ title, body, open }) => ({ title, body, open })) }
}
