import { ref, watch } from 'vue'

/** Browser-local: the reviewer keeps the compact header from one lesson to the next. */
const STORAGE_KEY = 'lessonDetailCollapsed'

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'true'
  } catch {
    return false
  }
}

// Module-level state: shared by the lesson view and the guided tour (which needs the cards shown).
const detailsCollapsed = ref<boolean>(readCollapsed())

watch(detailsCollapsed, (value) => {
  try {
    localStorage.setItem(STORAGE_KEY, String(value))
  } catch {
    // Storage unavailable (private mode...): the state only lasts for this page load.
  }
})

/**
 * Whether the lesson detail and workflow cards are collapsed into a compact bar.
 *
 * @example
 * const { detailsCollapsed, expandDetails } = useLessonDetailLayout()
 */
export function useLessonDetailLayout() {
  const expandDetails = (): void => {
    detailsCollapsed.value = false
  }
  return { detailsCollapsed, expandDetails }
}
