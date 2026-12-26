import { computed } from 'vue'
import { marked } from 'marked'

import type { LessonHebrewTerm, SynthesisCitation } from '@/api/types'
import { useHebrewDisplay } from '@/composables/useHebrewDisplay'
import { buildHebrewTermIndex, renderHebrewTerms } from '@/utils/hebrewText'
import { renderCitations, removeUnsafeLinks } from '@/utils/synthesisText'
import { escapePlainText } from '@/utils/transcriptText'

/**
 * Rendering of the texts of a synthesis: Hebrew terms in the user's display
 * mode, and numbered citations. The HTML is safe: texts are escaped first, so
 * they can only contain markdown.
 *
 * @example
 * const { termIndex, renderInline, renderContent } = useSynthesisText(
 *   () => version.hebrew_terms,
 *   () => version.citations,
 * )
 */
export function useSynthesisText(
  hebrewTerms: () => readonly LessonHebrewTerm[],
  citations: () => readonly SynthesisCitation[] = () => [],
) {
  const { settings, loadFromServer } = useHebrewDisplay()
  void loadFromServer()

  const termIndex = computed(() => buildHebrewTermIndex(hebrewTerms()))
  const citationNumbers = computed(
    () => new Map(citations().map((citation) => [citation.reference, citation.number])),
  )

  const prepare = (text: string): string =>
    renderHebrewTerms(escapePlainText(text), termIndex.value, settings.value)

  /** A title, a summary or a single paragraph. */
  const renderInline = (text: string): string => removeUnsafeLinks(marked.parseInline(prepare(text)) as string)

  /** The text of a section: paragraphs and citations. */
  const renderContent = (text: string): string =>
    renderCitations(removeUnsafeLinks(marked.parse(prepare(text)) as string), citationNumbers.value)

  return { termIndex, renderInline, renderContent }
}
