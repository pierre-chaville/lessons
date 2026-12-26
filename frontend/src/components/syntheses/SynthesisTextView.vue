<script setup lang="ts" generic="S extends PublishedSection">
import { useI18n } from 'vue-i18n'
import type {
  LessonHebrewTerm,
  PublishedSection,
  SynthesisCitation,
  SynthesisLessonReference,
} from '@/api/types'
import HebrewTermsLayer from '@/components/lessons/HebrewTermsLayer.vue'
import { useSynthesisText } from '@/composables/useSynthesisText'
import SynthesisCitationLayer from './SynthesisCitationLayer.vue'

const props = defineProps<{
  title: string | null
  chapters: readonly { id: number; title: string; sections: readonly S[] }[]
  citations: readonly SynthesisCitation[]
  lessons: readonly SynthesisLessonReference[]
  hebrewTerms: readonly LessonHebrewTerm[]
}>()

defineSlots<{
  /** Under the title, before the first chapter. */
  header?: (scope: { renderText: (text: string) => string }) => unknown
  /** Under the title of each section: state and actions. */
  section?: (scope: { section: S }) => unknown
}>()

const { t } = useI18n()
const { termIndex, renderInline, renderContent } = useSynthesisText(
  () => props.hebrewTerms,
  () => props.citations,
)
</script>

<template>
  <HebrewTermsLayer :terms="termIndex.byId">
    <SynthesisCitationLayer :citations="citations" :lessons="lessons" :render-text="renderInline">
      <article class="space-y-10">
        <h2
          v-if="title"
          class="text-2xl font-semibold text-gray-900 dark:text-white"
          v-html="renderInline(title)"
        />
        <slot name="header" :render-text="renderInline" />
        <section
          v-for="(chapter, index) in chapters"
          :id="`synthesis-chapter-${chapter.id}`"
          :key="chapter.id"
          class="scroll-mt-24 space-y-6"
        >
          <h3 class="text-xl font-semibold text-gray-900 dark:text-white">
            {{ index + 1 }}. <span v-html="renderInline(chapter.title)" />
          </h3>
          <section v-for="section in chapter.sections" :key="section.id">
            <h4 class="text-lg font-medium text-gray-900 dark:text-white" v-html="renderInline(section.title)" />
            <slot name="section" :section="section" />
            <div
              v-if="section.content"
              class="prose prose-indigo mt-2 max-w-none dark:prose-invert"
              v-html="renderContent(section.content)"
            />
            <p v-else class="mt-2 text-sm italic text-gray-500 dark:text-gray-400">
              {{ t('synthesis.text.notWritten') }}
            </p>
          </section>
        </section>
      </article>
    </SynthesisCitationLayer>
  </HebrewTermsLayer>
</template>
