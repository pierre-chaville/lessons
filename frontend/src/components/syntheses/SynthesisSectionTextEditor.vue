<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Dialog, DialogPanel, DialogTitle, TransitionChild, TransitionRoot } from '@headlessui/vue'
import { synthesesApi } from '@/api/syntheses'
import type {
  SynthesisLessonReference,
  SynthesisParagraph,
  SynthesisSection,
  SynthesisSectionTextUpdate,
} from '@/api/types'

const props = defineProps<{
  bookletId: number
  versionId: number
  /** Section to edit; null closes the dialog. */
  section: SynthesisSection | null
  lessons: readonly SynthesisLessonReference[]
  saving: boolean
}>()

const emit = defineEmits<{
  save: [update: SynthesisSectionTextUpdate]
  close: []
}>()

const { t } = useI18n()

// Copied when the dialog opens: a refresh of the version must not erase the edits in progress.
const title = ref('')
const content = ref('')
const original = ref<SynthesisSectionTextUpdate>({ content: '', content_revision: 0 })
const paragraphs = ref<SynthesisParagraph[]>([])
const paragraphsFailed = ref(false)
const textarea = ref<HTMLTextAreaElement | null>(null)

const isDirty = computed(() => content.value !== original.value.content)
const lessonTitles = computed(() => new Map(props.lessons.map((lesson) => [lesson.id, lesson.title])))

const loadParagraphs = async (sectionId: number) => {
  paragraphs.value = []
  paragraphsFailed.value = false
  try {
    const result = await synthesesApi.sectionParagraphs(props.bookletId, props.versionId, sectionId)
    if (props.section?.id === sectionId) paragraphs.value = result
  } catch {
    if (props.section?.id === sectionId) paragraphsFailed.value = true
  }
}

watch(
  () => props.section,
  (section) => {
    if (!section) return
    title.value = section.title
    content.value = section.content
    original.value = { content: section.content, content_revision: section.content_revision }
    void loadParagraphs(section.id)
  },
  { immediate: true },
)

/** Escape or a click outside must not lose the edits. */
const dismiss = () => {
  if (!isDirty.value) emit('close')
}

const insertCitation = async (reference: string) => {
  const cursor = textarea.value?.selectionEnd ?? content.value.length
  const before = content.value.slice(0, cursor)
  const citation = `${before === '' || /\s$/.test(before) ? '' : ' '}[${reference}]`
  content.value = before + citation + content.value.slice(cursor)
  await nextTick()
  textarea.value?.focus()
  textarea.value?.setSelectionRange(cursor + citation.length, cursor + citation.length)
}
</script>

<template>
  <TransitionRoot :show="section !== null" as="template">
    <Dialog class="relative z-50" @close="dismiss">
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
          <DialogPanel
            class="flex max-h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-lg bg-white shadow-xl dark:bg-gray-800"
          >
            <div class="border-b border-gray-200 px-6 py-4 dark:border-gray-700">
              <DialogTitle class="text-lg font-semibold text-gray-900 dark:text-white">{{ title }}</DialogTitle>
              <p class="mt-1 text-sm text-gray-600 dark:text-gray-400">{{ t('synthesis.text.editHint') }}</p>
            </div>
            <div class="grid min-h-0 flex-1 gap-4 overflow-y-auto p-6 lg:grid-cols-3">
              <textarea
                ref="textarea"
                v-model="content"
                rows="20"
                maxlength="100000"
                :aria-label="t('synthesis.text.edit')"
                class="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm leading-relaxed text-gray-900 focus:ring-2 focus:ring-indigo-500 lg:col-span-2 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100"
              />
              <div class="lg:max-h-[55vh] lg:overflow-y-auto">
                <h3 class="text-sm font-medium text-gray-900 dark:text-white">{{ t('synthesis.text.sources') }}</h3>
                <p v-if="paragraphsFailed" class="mt-2 text-sm text-red-600 dark:text-red-400">
                  {{ t('synthesis.text.sourcesError') }}
                </p>
                <ul class="mt-2 space-y-2">
                  <li
                    v-for="paragraph in paragraphs"
                    :key="paragraph.reference"
                    class="rounded-md bg-gray-50 p-3 text-xs dark:bg-gray-900/30"
                  >
                    <div class="flex items-start justify-between gap-2">
                      <p class="font-medium text-gray-900 dark:text-gray-100">
                        [{{ paragraph.reference }}] {{ lessonTitles.get(paragraph.lesson_id) }}
                      </p>
                      <button
                        type="button"
                        class="flex-shrink-0 font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                        :aria-label="t('synthesis.text.citeReference', { reference: paragraph.reference })"
                        @click="insertCitation(paragraph.reference)"
                      >
                        {{ t('synthesis.text.cite') }}
                      </button>
                    </div>
                    <p class="mt-1 whitespace-pre-line text-gray-600 dark:text-gray-300">{{ paragraph.text }}</p>
                  </li>
                </ul>
              </div>
            </div>
            <div class="flex justify-end gap-2 border-t border-gray-200 px-6 py-4 dark:border-gray-700">
              <button
                type="button"
                class="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
                @click="emit('close')"
              >
                {{ t('synthesis.cancel') }}
              </button>
              <button
                type="button"
                :disabled="saving || !isDirty"
                class="rounded-md bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                @click="emit('save', { content, content_revision: original.content_revision })"
              >
                {{ t('synthesis.edit.save') }}
              </button>
            </div>
          </DialogPanel>
        </TransitionChild>
      </div>
    </Dialog>
  </TransitionRoot>
</template>
