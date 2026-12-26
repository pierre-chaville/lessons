<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Disclosure, DisclosureButton, DisclosurePanel } from '@headlessui/vue'
import { ChevronRightIcon } from '@heroicons/vue/24/outline'
import type { SynthesisLessonStatus } from '@/api/types'

const props = defineProps<{
  lessons: SynthesisLessonStatus[]
  canExtract: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  /** Extract the ideas of these lessons. */
  extract: [lessonIds: number[]]
}>()

const { t } = useI18n()

const count = (state: SynthesisLessonStatus['ideas_state']) =>
  props.lessons.filter((lesson) => lesson.ideas_state === state).length

const summary = computed(() => [
  { key: 'ready', count: count('ready') },
  { key: 'in_progress', count: count('in_progress') },
  { key: 'outdated', count: count('outdated') },
  { key: 'missing', count: count('missing') },
])
const ideasCount = computed(() => props.lessons.reduce((total, lesson) => total + lesson.ideas_count, 0))
const notValidated = computed(() => props.lessons.filter((lesson) => !lesson.is_validated).length)
const toExtract = computed(() =>
  props.lessons.filter(
    (lesson) => lesson.has_edited_text && (lesson.ideas_state === 'missing' || lesson.ideas_state === 'outdated'),
  ),
)

const stateClass: Record<SynthesisLessonStatus['ideas_state'], string> = {
  ready: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400',
  in_progress: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300',
  outdated: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400',
  missing: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400',
}
</script>

<template>
  <section class="rounded-lg border border-gray-200 p-4 dark:border-gray-700">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h4 class="text-sm font-semibold text-gray-900 dark:text-white">{{ t('synthesis.lessons.title') }}</h4>
        <p class="mt-1 text-sm text-gray-600 dark:text-gray-300">
          {{ t('synthesis.lessons.total', { lessons: lessons.length, ideas: ideasCount }) }}
          <template v-for="item in summary" :key="item.key">
            <span v-if="item.count > 0"> · {{ t(`synthesis.lessons.count.${item.key}`, { count: item.count }) }}</span>
          </template>
        </p>
        <p v-if="notValidated > 0" class="mt-1 text-xs text-amber-700 dark:text-amber-400">
          {{ t('synthesis.lessons.notValidated', { count: notValidated }) }}
        </p>
      </div>
      <button
        v-if="canExtract && toExtract.length > 0"
        type="button"
        class="rounded-md border border-indigo-300 px-3 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-indigo-700 dark:text-indigo-300 dark:hover:bg-indigo-900/20"
        :disabled="busy"
        @click="emit('extract', toExtract.map((lesson) => lesson.lesson_id))"
      >
        {{ t('synthesis.lessons.extract', { count: toExtract.length }) }}
      </button>
    </div>

    <Disclosure v-if="lessons.length > 0" v-slot="{ open }">
      <DisclosureButton
        class="mt-3 inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
      >
        <ChevronRightIcon :class="['h-3.5 w-3.5 transition-transform', open ? 'rotate-90' : '']" />
        {{ t('synthesis.lessons.detail') }}
      </DisclosureButton>
      <DisclosurePanel class="mt-2 max-h-80 space-y-1 overflow-y-auto">
        <div v-for="lesson in lessons" :key="lesson.lesson_id" class="flex items-center gap-3 text-sm">
          <a
            :href="`/lessons/${lesson.hashid}`"
            target="_blank"
            rel="noopener"
            class="min-w-0 flex-1 truncate text-gray-900 hover:underline dark:text-gray-100"
          >
            {{ lesson.title }}
          </a>
          <span v-if="!lesson.is_validated" class="text-xs text-amber-700 dark:text-amber-400">
            {{ t('synthesis.lessons.lessonNotValidated') }}
          </span>
          <span v-if="!lesson.has_edited_text" class="text-xs text-red-600 dark:text-red-400">
            {{ t('synthesis.lessons.noEditedText') }}
          </span>
          <span :class="['rounded-full px-2 py-0.5 text-xs font-medium', stateClass[lesson.ideas_state]]">
            {{
              lesson.ideas_state === 'ready'
                ? t('synthesis.ideasCount', { count: lesson.ideas_count })
                : t(`synthesis.lessons.state.${lesson.ideas_state}`)
            }}
          </span>
        </div>
      </DisclosurePanel>
    </Disclosure>
  </section>
</template>
