<script setup lang="ts">
/**
 * Wraps the text of a synthesis: a click on a citation (see `renderCitations`)
 * opens a popover with the cited paragraph and a link to its lesson.
 *
 * The citations are inside rendered HTML, so one shared popover is driven by
 * event delegation, as in HebrewTermsLayer.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { XMarkIcon } from '@heroicons/vue/24/outline'
import type { SynthesisCitation, SynthesisLessonReference } from '@/api/types'

const props = defineProps<{
  citations: readonly SynthesisCitation[]
  lessons: readonly SynthesisLessonReference[]
  /** HTML of a text, with Hebrew terms in the user's display mode. */
  renderText: (text: string) => string
}>()

const GAP_PX = 6
const MARGIN_PX = 8

const { t } = useI18n()

const root = ref<HTMLElement | null>(null)
const popover = ref<HTMLElement | null>(null)
const active = ref<SynthesisCitation | null>(null)
const position = ref({ top: 0, left: 0 })
let anchor: HTMLElement | null = null

const lesson = computed(() => props.lessons.find((item) => item.id === active.value?.lesson_id) ?? null)

const citationElement = (target: EventTarget | null): HTMLElement | null =>
  target instanceof Element ? target.closest<HTMLElement>('[data-citation]') : null

const close = () => {
  active.value = null
  anchor = null
}

const place = () => {
  if (!anchor || !popover.value) return
  // The text was rendered again (e.g. another Hebrew display mode).
  if (!anchor.isConnected) {
    close()
    return
  }
  const rect = anchor.getBoundingClientRect()
  const { offsetWidth: width, offsetHeight: height } = popover.value
  const below = rect.bottom + GAP_PX
  const above = rect.top - height - GAP_PX
  const top = below + height > window.innerHeight - MARGIN_PX && above > MARGIN_PX ? above : below
  const left = Math.max(MARGIN_PX, Math.min(rect.left, window.innerWidth - width - MARGIN_PX))
  position.value = { top, left }
}

const onClick = async (event: MouseEvent) => {
  const element = citationElement(event.target)
  if (!element) return
  const isSame = element === anchor
  close()
  if (isSame) return
  active.value = props.citations.find((item) => item.number === Number(element.dataset.citation)) ?? null
  if (!active.value) return
  anchor = element
  await nextTick()
  place()
  popover.value?.focus({ preventScroll: true })
}

const onDocumentKeyDown = (event: KeyboardEvent) => {
  if (event.key !== 'Escape' || !active.value) return
  const element = anchor
  close()
  element?.focus()
}

const onDocumentPointerDown = (event: PointerEvent) => {
  if (!active.value || (event.target instanceof Node && popover.value?.contains(event.target))) return
  // A click on a citation of this text is handled by onClick.
  const element = citationElement(event.target)
  if (!element || !root.value?.contains(element)) close()
}

onMounted(() => {
  document.addEventListener('keydown', onDocumentKeyDown)
  document.addEventListener('pointerdown', onDocumentPointerDown)
  window.addEventListener('scroll', place, true)
  window.addEventListener('resize', place)
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onDocumentKeyDown)
  document.removeEventListener('pointerdown', onDocumentPointerDown)
  window.removeEventListener('scroll', place, true)
  window.removeEventListener('resize', place)
})
</script>

<template>
  <div ref="root" @click="onClick">
    <slot />
  </div>

  <Teleport to="body">
    <div
      v-if="active"
      ref="popover"
      role="dialog"
      tabindex="-1"
      :aria-label="t('synthesis.citation.title', { number: active.number })"
      class="fixed z-40 w-96 max-w-[calc(100vw-1rem)] rounded-lg border border-gray-200 bg-white p-4 text-sm shadow-lg focus:outline-none dark:border-gray-700 dark:bg-gray-800"
      :style="{ top: `${position.top}px`, left: `${position.left}px` }"
    >
      <div class="flex items-start justify-between gap-2">
        <p class="font-medium text-gray-900 dark:text-white">
          [{{ active.number }}] {{ lesson?.title ?? t('synthesis.citation.unavailable') }}
        </p>
        <button
          type="button"
          class="rounded p-0.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
          :aria-label="t('synthesis.close')"
          @click="close"
        >
          <XMarkIcon class="h-4 w-4" />
        </button>
      </div>
      <p
        v-if="active.text"
        class="mt-2 max-h-60 overflow-y-auto text-gray-700 dark:text-gray-300"
        v-html="renderText(active.text)"
      />
      <a
        v-if="lesson"
        :href="`/lessons/${lesson.hashid}`"
        target="_blank"
        rel="noopener"
        class="mt-2 inline-block text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
      >
        {{ t('synthesis.citation.openLesson') }}
      </a>
    </div>
  </Teleport>
</template>
