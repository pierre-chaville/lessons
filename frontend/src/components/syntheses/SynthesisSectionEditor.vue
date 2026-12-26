<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import type { SynthesisSectionUpdate } from '@/api/types'

defineProps<{
  /** Sections of a chapter, or the ones that are not in the plan (chapterKey null). */
  sections: SynthesisSectionUpdate[]
  chapterKey: string | null
  chapters: { key: string; label: string }[]
}>()

const emit = defineEmits<{
  change: [sectionId: number, patch: Partial<Pick<SynthesisSectionUpdate, 'title' | 'summary'>>]
  reorder: [index: number, offset: -1 | 1]
  move: [sectionId: number, chapterKey: string | null]
}>()

const { t } = useI18n()

const value = (event: Event): string =>
  (event.target as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement).value

const inputClass =
  'rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:ring-2 focus:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100'
const arrowClass =
  'rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700'
</script>

<template>
  <div class="space-y-3">
    <div
      v-for="(section, index) in sections"
      :key="section.id"
      class="space-y-2 rounded-md border border-gray-200 p-3 dark:border-gray-700"
    >
      <div class="flex flex-wrap items-center gap-2">
        <input
          :value="section.title"
          type="text"
          maxlength="500"
          :aria-label="t('synthesis.edit.sectionTitle')"
          :placeholder="t('synthesis.edit.sectionTitle')"
          :class="[inputClass, 'min-w-64 flex-1 font-medium']"
          @input="emit('change', section.id, { title: value($event) })"
        />
        <select
          :value="chapterKey ?? ''"
          :aria-label="t('synthesis.edit.moveTo')"
          :class="[inputClass, 'max-w-60']"
          @change="emit('move', section.id, value($event) || null)"
        >
          <option value="">{{ t('synthesis.edit.outOfPlan') }}</option>
          <option v-for="chapter in chapters" :key="chapter.key" :value="chapter.key">{{ chapter.label }}</option>
        </select>
        <button
          type="button"
          :class="arrowClass"
          :disabled="index === 0"
          :aria-label="t('preferences.moveUp')"
          @click="emit('reorder', index, -1)"
        >
          ↑
        </button>
        <button
          type="button"
          :class="arrowClass"
          :disabled="index === sections.length - 1"
          :aria-label="t('preferences.moveDown')"
          @click="emit('reorder', index, 1)"
        >
          ↓
        </button>
      </div>
      <textarea
        :value="section.summary"
        rows="2"
        maxlength="5000"
        :aria-label="t('synthesis.edit.summary')"
        :placeholder="t('synthesis.edit.summary')"
        :class="[inputClass, 'w-full']"
        @input="emit('change', section.id, { summary: value($event) })"
      />
    </div>
  </div>
</template>
