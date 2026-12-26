/** Text of a synthesis: citations written `[E12:P003]` by the server, and progress of the writing. */
import type { SynthesisVersion } from '@/api/types'

/** What can be launched; `write` is limited to the missing sections, `section` to one of them. */
export type SynthesisLaunchStep = 'group' | 'plan' | 'write' | 'rewrite' | 'section'

const CITATION = /\[(E\d+:P\d+)\]/g

const CITATION_CLASS =
  'rounded px-0.5 font-medium text-indigo-600 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500 dark:text-indigo-400'

/** Replace the references of a rendered text by buttons handled by SynthesisCitationLayer. */
export function renderCitations(html: string, numbers: ReadonlyMap<string, number>): string {
  return html.replace(CITATION, (_match, reference: string) => {
    const number = numbers.get(reference)
    if (number === undefined) return ''
    return `<sup><button type="button" class="${CITATION_CLASS}" data-citation="${number}" aria-haspopup="dialog">[${number}]</button></sup>`
  })
}

/** Keep only web links: a markdown link could otherwise run a script. */
export function removeUnsafeLinks(html: string): string {
  return html.replace(/ href="(?!https?:\/\/)[^"]*"/gi, '')
}

/** Sections of the plan, and how many of them have a text. */
export function writingProgress(version: SynthesisVersion): { written: number; total: number } {
  const sections = version.chapters.flatMap((chapter) => chapter.sections)
  return { written: sections.filter((section) => section.content !== '').length, total: sections.length }
}
