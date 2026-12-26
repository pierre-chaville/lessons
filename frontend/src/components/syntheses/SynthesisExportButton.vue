<script setup lang="ts">
/** Button and dialog to export a synthesis to Word, PDF or Markdown. */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Dialog, DialogPanel, DialogTitle, TransitionChild, TransitionRoot } from '@headlessui/vue'
import { ArrowDownTrayIcon } from '@heroicons/vue/24/outline'
import type { SynthesisExportOptions } from '@/api/types'
import HebrewDisplayCustomize from '@/components/layout/HebrewDisplayCustomize.vue'
import {
  DEFAULT_EXPORT_HEBREW_FORMS,
  useHebrewDisplay,
  type HebrewDisplayForms,
} from '@/composables/useHebrewDisplay'
import { useToast } from '@/composables/useToast'
import { downloadBlob, toFilename } from '@/utils/downloadBlob'

const props = defineProps<{
  title: string | null
  /** Whether the text contains Hebrew terms whose display can be chosen. */
  hasHebrewTerms: boolean
  exportDocument: (options: SynthesisExportOptions) => Promise<Blob>
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { settings } = useHebrewDisplay()

const FORMATS = [
  { value: 'docx', label: 'WORD' },
  { value: 'pdf', label: 'PDF' },
  { value: 'md', label: 'MARKDOWN' },
] as const satisfies readonly { value: SynthesisExportOptions['format']; label: string }[]

const isOpen = ref(false)
const isExporting = ref(false)
const format = ref<SynthesisExportOptions['format']>('docx')
const includeContents = ref(true)
const includeParagraphs = ref(false)
const hebrewForms = ref<HebrewDisplayForms>({ ...DEFAULT_EXPORT_HEBREW_FORMS })

const close = () => {
  if (!isExporting.value) isOpen.value = false
}

const submit = async () => {
  isExporting.value = true
  try {
    const blob = await props.exportDocument({
      format: format.value,
      lang: locale.value,
      include_table_of_contents: includeContents.value,
      include_cited_paragraphs: includeParagraphs.value,
      hebrew: props.hasHebrewTerms
        ? { ...hebrewForms.value, quotations_in_hebrew: settings.value.quotations_in_hebrew }
        : undefined,
    })
    downloadBlob(blob, `${toFilename(props.title, 'synthesis')}.${format.value}`)
    isOpen.value = false
  } catch {
    toast.error(t('lessons.exportFailed'))
  } finally {
    isExporting.value = false
  }
}

const checkboxClass = 'h-4 w-4 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500'
</script>

<template>
  <button
    type="button"
    class="inline-flex items-center gap-2 rounded-md border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
    @click="isOpen = true"
  >
    <ArrowDownTrayIcon class="h-4 w-4" />
    {{ t('synthesis.export.open') }}
  </button>

  <TransitionRoot :show="isOpen" as="template">
    <Dialog class="relative z-50" @close="close">
      <TransitionChild
        as="template"
        enter="duration-200 ease-out"
        enter-from="opacity-0"
        enter-to="opacity-100"
        leave="duration-150 ease-in"
        leave-from="opacity-100"
        leave-to="opacity-0"
      >
        <div class="fixed inset-0 bg-black/30" aria-hidden="true" />
      </TransitionChild>
      <div class="fixed inset-0 flex items-center justify-center p-4">
        <TransitionChild
          as="template"
          enter="duration-200 ease-out"
          enter-from="opacity-0 scale-95"
          enter-to="opacity-100 scale-100"
          leave="duration-150 ease-in"
          leave-from="opacity-100 scale-100"
          leave-to="opacity-0 scale-95"
        >
          <DialogPanel class="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-lg bg-white p-6 shadow-xl dark:bg-gray-800">
            <DialogTitle class="text-lg font-semibold text-gray-900 dark:text-white">
              {{ t('synthesis.export.title') }}
            </DialogTitle>
            <form class="mt-4 space-y-5" @submit.prevent="submit">
              <fieldset>
                <legend class="mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                  {{ t('lessons.exportFormatLabel') }}
                </legend>
                <div class="flex gap-4">
                  <label
                    v-for="item in FORMATS"
                    :key="item.value"
                    class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300"
                  >
                    <input
                      v-model="format"
                      type="radio"
                      name="synthesis-export-format"
                      :value="item.value"
                      class="h-4 w-4 border-gray-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    {{ item.label }}
                  </label>
                </div>
              </fieldset>

              <div v-if="hasHebrewTerms">
                <p class="mb-1 text-sm font-medium text-gray-700 dark:text-gray-300">
                  {{ t('lessons.exportHebrewLabel') }}
                </p>
                <p class="mb-3 text-xs text-gray-500 dark:text-gray-400">{{ t('lessons.exportHebrewHelp') }}</p>
                <HebrewDisplayCustomize v-model="hebrewForms" />
              </div>

              <div class="space-y-2 text-sm text-gray-700 dark:text-gray-300">
                <label class="flex items-center gap-2">
                  <input v-model="includeContents" type="checkbox" :class="checkboxClass" />
                  {{ t('booklets.includeTableOfContents') }}
                </label>
                <label class="flex items-center gap-2">
                  <input v-model="includeParagraphs" type="checkbox" :class="checkboxClass" />
                  {{ t('synthesis.export.citedParagraphs') }}
                </label>
                <p class="text-xs text-gray-500 dark:text-gray-400">{{ t('synthesis.export.citedParagraphsHint') }}</p>
              </div>

              <div class="flex justify-end gap-2">
                <button
                  type="button"
                  :disabled="isExporting"
                  class="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
                  @click="close"
                >
                  {{ t('synthesis.cancel') }}
                </button>
                <button
                  type="submit"
                  :disabled="isExporting"
                  class="rounded-md bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {{ t(isExporting ? 'lessons.exporting' : 'lessons.exportAction') }}
                </button>
              </div>
            </form>
          </DialogPanel>
        </TransitionChild>
      </div>
    </Dialog>
  </TransitionRoot>
</template>
