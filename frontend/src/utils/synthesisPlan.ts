/** Editable copy of the plan of a synthesis, and the moves the editor can make. */
import type { SynthesisPlanUpdate, SynthesisSectionUpdate, SynthesisVersion } from '@/api/types'

export interface ChapterDraft {
  /** Stable key: a new chapter has no id yet. */
  key: string
  id: number | null
  title: string
  summary: string
  sections: SynthesisSectionUpdate[]
}

export interface PlanDraft {
  title: string
  chapters: ChapterDraft[]
  unplanned: SynthesisSectionUpdate[]
}

export function toPlanDraft(version: SynthesisVersion): PlanDraft {
  const copySections = (sections: SynthesisSectionUpdate[]) =>
    sections.map(({ id, title, summary }) => ({ id, title, summary }))
  return {
    title: version.title ?? '',
    chapters: version.chapters.map((chapter) => ({
      key: `chapter-${chapter.id}`,
      id: chapter.id,
      title: chapter.title,
      summary: chapter.summary,
      sections: copySections(chapter.sections),
    })),
    unplanned: copySections(version.unplanned_sections),
  }
}

export function toPlanUpdate(draft: PlanDraft, revision: number): SynthesisPlanUpdate {
  return {
    revision,
    title: draft.title.trim() || null,
    chapters: draft.chapters.map(({ id, title, summary, sections }) => ({ id, title, summary, sections })),
    unplanned_sections: draft.unplanned,
  }
}

/** Move an item one place up or down, if possible. */
export function moveItem<T>(items: T[], index: number, offset: -1 | 1): void {
  const target = index + offset
  if (target < 0 || target >= items.length) return
  const [item] = items.splice(index, 1)
  items.splice(target, 0, item)
}

/** Move a section to the end of a chapter, or out of the plan (null). */
export function moveSection(draft: PlanDraft, sectionId: number, chapterKey: string | null): void {
  const target = chapterKey === null ? draft.unplanned : draft.chapters.find((c) => c.key === chapterKey)?.sections
  if (!target) return
  for (const list of [draft.unplanned, ...draft.chapters.map((chapter) => chapter.sections)]) {
    const index = list.findIndex((section) => section.id === sectionId)
    if (index === -1) continue
    if (list !== target) target.push(...list.splice(index, 1))
    return
  }
}

/** Remove a chapter; its sections leave the plan but are not lost. */
export function removeChapter(draft: PlanDraft, index: number): void {
  const [chapter] = draft.chapters.splice(index, 1)
  if (chapter) draft.unplanned.push(...chapter.sections)
}

export function isPlanValid(draft: PlanDraft): boolean {
  const sections = [...draft.unplanned, ...draft.chapters.flatMap((chapter) => chapter.sections)]
  return [...draft.chapters, ...sections].every((item) => item.title.trim() !== '')
}
