import { ref, watch } from 'vue'

import { lessonsApi } from '@/api/lessons'
import type { LessonIdeas } from '@/api/types'

export interface LessonIdeasSource {
  hashid: string
  /** The ideas are reloaded each time a processing step starts or ends. */
  processStatus: string | null | undefined
  /** Editing the text can make the ideas outdated. */
  editedMarkdown: string | null | undefined
}

/**
 * Current ideas of a lesson (`null` when they were never extracted).
 *
 * @example
 * const { ideas, loadFailed } = useLessonIdeas(() => ({ hashid, processStatus, editedMarkdown }))
 */
export function useLessonIdeas(source: () => LessonIdeasSource) {
  const ideas = ref<LessonIdeas | null>(null)
  const loadFailed = ref(false)
  let requestId = 0

  const load = async (hashid: string) => {
    const current = ++requestId
    try {
      const result = await lessonsApi.ideas(hashid)
      if (current !== requestId) return
      ideas.value = result
      loadFailed.value = false
    } catch {
      if (current === requestId) loadFailed.value = true
    }
  }

  watch(
    () => {
      const { hashid, processStatus, editedMarkdown } = source()
      return [hashid, processStatus, editedMarkdown] as const
    },
    ([hashid], previous) => {
      if (previous && previous[0] !== hashid) ideas.value = null
      void load(hashid)
    },
    { immediate: true },
  )

  return { ideas, loadFailed }
}
