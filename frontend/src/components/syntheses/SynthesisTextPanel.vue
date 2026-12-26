<script setup lang="ts">
/** Text of a version for the people who make it: state of each section, editing and writing again. */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { SynthesisSection, SynthesisSectionTextUpdate, SynthesisVersion } from '@/api/types'
import SynthesisSectionTextEditor from './SynthesisSectionTextEditor.vue'
import SynthesisTextView from './SynthesisTextView.vue'

const props = defineProps<{
  bookletId: number
  version: SynthesisVersion
  canEdit: boolean
  canWrite: boolean
  busy: boolean
  /** Resolves to false when the text could not be saved. */
  saveSection: (sectionId: number, update: SynthesisSectionTextUpdate) => Promise<boolean>
}>()

const emit = defineEmits<{ rewrite: [section: SynthesisSection] }>()

const { t } = useI18n()

const editedSection = ref<SynthesisSection | null>(null)

const save = async (update: SynthesisSectionTextUpdate) => {
  if (editedSection.value && (await props.saveSection(editedSection.value.id, update))) editedSection.value = null
}

const badgeClass = 'rounded px-1.5 py-0.5'
const warningClass = `${badgeClass} bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-200`
const actionClass =
  'font-medium text-indigo-600 hover:underline disabled:cursor-not-allowed disabled:opacity-50 dark:text-indigo-400'
</script>

<template>
  <SynthesisTextView
    :title="version.title"
    :chapters="version.chapters"
    :citations="version.citations"
    :lessons="version.lessons"
    :hebrew-terms="version.hebrew_terms"
  >
    <template #section="{ section }">
      <div class="mt-1 flex flex-wrap items-center gap-2 text-xs">
        <span
          v-if="section.is_edited"
          :class="[badgeClass, 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200']"
        >
          {{ t('synthesis.text.edited') }}
        </span>
        <span v-if="section.content_report?.uncited_paragraphs" :class="warningClass">
          {{ t('synthesis.text.uncited', { count: section.content_report.uncited_paragraphs }) }}
        </span>
        <span
          v-if="section.content_report?.unknown_references"
          :class="warningClass"
          :title="t('synthesis.text.unknownReferencesHint')"
        >
          {{ t('synthesis.text.unknownReferences', { count: section.content_report.unknown_references }) }}
        </span>
        <button v-if="canEdit" type="button" :class="actionClass" :disabled="busy" @click="editedSection = section">
          {{ t('synthesis.text.edit') }}
        </button>
        <button v-if="canWrite" type="button" :class="actionClass" :disabled="busy" @click="emit('rewrite', section)">
          {{ t(section.content ? 'synthesis.text.rewrite' : 'synthesis.text.write') }}
        </button>
      </div>
    </template>
  </SynthesisTextView>

  <SynthesisSectionTextEditor
    :booklet-id="bookletId"
    :version-id="version.id"
    :section="editedSection"
    :lessons="version.lessons"
    :saving="busy"
    @save="save"
    @close="editedSection = null"
  />
</template>
