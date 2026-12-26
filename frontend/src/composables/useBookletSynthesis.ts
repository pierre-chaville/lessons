import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { synthesesApi } from '@/api/syntheses'
import type { BookletSynthesisOverview, SynthesisVersion } from '@/api/types'
import { writingProgress } from '@/utils/synthesisText'

const POLL_INTERVAL_MS = 8000

/**
 * State of the synthesis of a booklet: lessons, versions, running step and
 * content of the displayed version. Refreshed while something is running.
 *
 * @example
 * const { overview, version, refresh } = useBookletSynthesis(() => props.bookletId)
 */
export function useBookletSynthesis(bookletId: () => number) {
  const overview = ref<BookletSynthesisOverview | null>(null)
  const version = ref<SynthesisVersion | null>(null)
  /** Version chosen by the user; null follows the current version. */
  const selectedVersionId = ref<number | null>(null)
  const loadFailed = ref(false)
  let requestId = 0
  /** Latest completed step seen: another one means that there is a new result to show. */
  let completedTaskId: number | null = null
  let isContentStale = false
  let timer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  const isStepRunning = computed(() => ['pending', 'running'].includes(overview.value?.task?.status ?? ''))
  const isExtracting = computed(
    () => overview.value?.lessons.some((lesson) => lesson.ideas_state === 'in_progress') ?? false,
  )

  const stopTimer = () => {
    if (timer) clearTimeout(timer)
    timer = null
  }

  /** @param reloadContent also reload the displayed version (changed by someone else). */
  const refresh = async (reloadContent = false) => {
    const current = ++requestId
    const id = bookletId()
    if (reloadContent) isContentStale = true
    stopTimer()
    try {
      const nextOverview = await synthesesApi.overview(id)
      if (current !== requestId) return
      const task = nextOverview.task
      if (task?.status === 'completed' && task.id !== completedTaskId) {
        // A finished grouping or plan made its result the current version: show it.
        if (overview.value && task.task_type !== 'synthesis_write') selectedVersionId.value = null
        completedTaskId = task.id
        isContentStale = true
      }
      overview.value = nextOverview
      const summary =
        nextOverview.versions.find((item) => item.id === selectedVersionId.value) ??
        nextOverview.versions.find((item) => item.is_current)
      const versionId = summary?.id
      // The sections are saved one by one: show them as soon as they are written.
      if (summary && version.value && summary.written_sections_count !== writingProgress(version.value).written) {
        isContentStale = true
      }
      if (versionId == null) {
        version.value = null
      } else if (isContentStale || version.value?.id !== versionId) {
        const nextVersion = await synthesesApi.version(id, versionId)
        if (current !== requestId) return
        version.value = nextVersion
        isContentStale = false
      }
      loadFailed.value = false
    } catch {
      if (current === requestId) loadFailed.value = true
    } finally {
      if (current === requestId && !disposed && (isStepRunning.value || isExtracting.value)) {
        timer = setTimeout(() => void refresh(), POLL_INTERVAL_MS)
      }
    }
  }

  const selectVersion = (versionId: number) => {
    selectedVersionId.value = versionId
    return refresh()
  }

  watch(
    bookletId,
    () => {
      overview.value = null
      version.value = null
      selectedVersionId.value = null
      void refresh()
    },
    { immediate: true },
  )

  onBeforeUnmount(() => {
    disposed = true
    requestId += 1
    stopTimer()
  })

  return { overview, version, loadFailed, isStepRunning, isExtracting, refresh, selectVersion }
}
