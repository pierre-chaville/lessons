<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { isAxiosError } from 'axios'
import { ArrowLeftIcon } from '@heroicons/vue/24/outline'
import { synthesesApi } from '@/api/syntheses'
import type { PublishedSynthesis, SynthesisExportOptions } from '@/api/types'
import SynthesisExportButton from '@/components/syntheses/SynthesisExportButton.vue'
import SynthesisTextView from '@/components/syntheses/SynthesisTextView.vue'

const props = defineProps<{ bookletId: number | null }>()
const emit = defineEmits<{ back: [] }>()

const { t } = useI18n()

const synthesis = ref<PublishedSynthesis | null>(null)
const errorKey = ref<string | null>(null)

const exportSynthesis = (options: SynthesisExportOptions): Promise<Blob> => {
  if (!synthesis.value) return Promise.reject(new Error('No synthesis to export'))
  return synthesesApi.exportPublished(synthesis.value.booklet_id, options)
}

const goToChapter = (chapterId: number) =>
  document.getElementById(`synthesis-chapter-${chapterId}`)?.scrollIntoView({ behavior: 'smooth' })

watch(
  () => props.bookletId,
  async (id) => {
    synthesis.value = null
    errorKey.value = id === null ? 'syntheses.notFound' : null
    if (id === null) return
    try {
      const result = await synthesesApi.published(id)
      if (props.bookletId === id) synthesis.value = result
    } catch (error) {
      if (props.bookletId !== id) return
      const isMissing = isAxiosError(error) && error.response?.status === 404
      errorKey.value = isMissing ? 'syntheses.notFound' : 'syntheses.loadError'
    }
  },
  { immediate: true },
)
</script>

<template>
  <div>
    <div class="mb-6 flex items-center justify-between gap-3">
      <button
        type="button"
        class="inline-flex items-center gap-1 text-sm text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white"
        @click="emit('back')"
      >
        <ArrowLeftIcon class="h-4 w-4" />
        {{ t('syntheses.back') }}
      </button>
      <SynthesisExportButton
        v-if="synthesis"
        :title="synthesis.title"
        :has-hebrew-terms="synthesis.hebrew_terms.length > 0"
        :export-document="exportSynthesis"
      />
    </div>

    <p v-if="errorKey" class="py-8 text-center text-sm text-red-600 dark:text-red-400">{{ t(errorKey) }}</p>
    <p v-else-if="!synthesis" class="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
      {{ t('synthesis.loading') }}
    </p>
    <div v-else class="rounded-lg bg-white p-6 shadow-sm sm:p-10 dark:bg-gray-800">
      <SynthesisTextView
        :title="synthesis.title"
        :chapters="synthesis.chapters"
        :citations="synthesis.citations"
        :lessons="synthesis.lessons"
        :hebrew-terms="synthesis.hebrew_terms"
      >
        <template #header="{ renderText }">
          <nav v-if="synthesis.chapters.length > 1" :aria-label="t('syntheses.contents')">
            <ol class="list-inside list-decimal space-y-1 text-sm text-indigo-600 dark:text-indigo-400">
              <li v-for="chapter in synthesis.chapters" :key="chapter.id">
                <button
                  type="button"
                  class="text-left hover:underline"
                  @click="goToChapter(chapter.id)"
                  v-html="renderText(chapter.title)"
                />
              </li>
            </ol>
          </nav>
        </template>
      </SynthesisTextView>
    </div>
  </div>
</template>
