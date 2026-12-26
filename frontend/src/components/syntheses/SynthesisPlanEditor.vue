<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { SynthesisPlanUpdate, SynthesisSectionUpdate, SynthesisVersion } from '@/api/types'
import {
  isPlanValid,
  moveItem,
  moveSection,
  removeChapter,
  toPlanDraft,
  toPlanUpdate,
} from '@/utils/synthesisPlan'
import SynthesisSectionEditor from './SynthesisSectionEditor.vue'

const props = defineProps<{
  version: SynthesisVersion
  saving: boolean
}>()

const emit = defineEmits<{
  save: [plan: SynthesisPlanUpdate]
  cancel: []
}>()

const { t } = useI18n()

// Copied once: a refresh of the version must not erase the edits in progress.
const draft = ref(toPlanDraft(props.version))
const revision = props.version.revision
let newChapters = 0

const chapterOptions = computed(() =>
  draft.value.chapters.map((chapter, index) => ({ key: chapter.key, label: `${index + 1}. ${chapter.title}` })),
)
const isValid = computed(() => isPlanValid(draft.value))

const addChapter = () => {
  newChapters += 1
  draft.value.chapters.push({ key: `new-${newChapters}`, id: null, title: '', summary: '', sections: [] })
}

const changeSection = (
  sections: SynthesisSectionUpdate[],
  sectionId: number,
  patch: Partial<Pick<SynthesisSectionUpdate, 'title' | 'summary'>>,
) => {
  const section = sections.find((item) => item.id === sectionId)
  if (section) Object.assign(section, patch)
}

const inputClass =
  'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:ring-2 focus:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100'
const smallButtonClass =
  'rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700'
</script>

<template>
  <form class="space-y-6" @submit.prevent="isValid && emit('save', toPlanUpdate(draft, revision))">
    <label class="block text-sm font-medium text-gray-700 dark:text-gray-300">
      {{ t('synthesis.edit.title') }}
      <input v-model="draft.title" type="text" maxlength="500" :class="[inputClass, 'mt-1']" />
    </label>

    <section
      v-for="(chapter, index) in draft.chapters"
      :key="chapter.key"
      class="space-y-3 rounded-lg bg-gray-50 p-4 dark:bg-gray-900/30"
    >
      <div class="flex items-center gap-2">
        <span class="text-sm font-semibold text-gray-700 dark:text-gray-300">{{ index + 1 }}.</span>
        <input
          v-model="chapter.title"
          type="text"
          maxlength="500"
          :aria-label="t('synthesis.edit.chapterTitle')"
          :placeholder="t('synthesis.edit.chapterTitle')"
          :class="[inputClass, 'font-semibold']"
        />
        <button
          type="button"
          :class="smallButtonClass"
          :disabled="index === 0"
          :aria-label="t('preferences.moveUp')"
          @click="moveItem(draft.chapters, index, -1)"
        >
          ↑
        </button>
        <button
          type="button"
          :class="smallButtonClass"
          :disabled="index === draft.chapters.length - 1"
          :aria-label="t('preferences.moveDown')"
          @click="moveItem(draft.chapters, index, 1)"
        >
          ↓
        </button>
        <button
          type="button"
          class="whitespace-nowrap rounded border border-red-300 px-2 py-1 text-xs text-red-700 hover:bg-red-50 dark:border-red-700 dark:text-red-300 dark:hover:bg-red-900/20"
          :title="t('synthesis.edit.removeChapterHint')"
          @click="removeChapter(draft, index)"
        >
          {{ t('synthesis.edit.removeChapter') }}
        </button>
      </div>
      <textarea
        v-model="chapter.summary"
        rows="2"
        maxlength="5000"
        :aria-label="t('synthesis.edit.summary')"
        :placeholder="t('synthesis.edit.summary')"
        :class="inputClass"
      />
      <SynthesisSectionEditor
        :sections="chapter.sections"
        :chapter-key="chapter.key"
        :chapters="chapterOptions"
        @change="(id, patch) => changeSection(chapter.sections, id, patch)"
        @reorder="(position, offset) => moveItem(chapter.sections, position, offset)"
        @move="(id, key) => moveSection(draft, id, key)"
      />
    </section>

    <button type="button" :class="smallButtonClass" @click="addChapter">+ {{ t('synthesis.edit.addChapter') }}</button>

    <section v-if="draft.unplanned.length > 0" class="space-y-3">
      <h4 class="text-sm font-semibold text-gray-900 dark:text-white">
        {{ t('synthesis.unplanned', { count: draft.unplanned.length }) }}
      </h4>
      <SynthesisSectionEditor
        :sections="draft.unplanned"
        :chapter-key="null"
        :chapters="chapterOptions"
        @change="(id, patch) => changeSection(draft.unplanned, id, patch)"
        @reorder="(position, offset) => moveItem(draft.unplanned, position, offset)"
        @move="(id, key) => moveSection(draft, id, key)"
      />
    </section>

    <div class="sticky bottom-0 flex items-center justify-end gap-3 bg-white py-3 dark:bg-gray-800">
      <p v-if="!isValid" class="text-xs text-red-600 dark:text-red-400">{{ t('synthesis.edit.titleRequired') }}</p>
      <button
        type="button"
        class="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
        :disabled="saving"
        @click="emit('cancel')"
      >
        {{ t('synthesis.cancel') }}
      </button>
      <button
        type="submit"
        class="rounded-md bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        :disabled="saving || !isValid"
      >
        {{ t('synthesis.edit.save') }}
      </button>
    </div>
  </form>
</template>
