<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { SynthesisVersion } from '@/api/types'
import SynthesisIdeaList from './SynthesisIdeaList.vue'
import SynthesisSectionCard from './SynthesisSectionCard.vue'

const props = defineProps<{
  version: SynthesisVersion
  /** HTML of a text, with Hebrew terms in the user's display mode. */
  renderText: (text: string) => string
}>()

const { t } = useI18n()

const ideasById = computed(() => new Map(props.version.ideas.map((idea) => [idea.id, idea])))
const lessonsById = computed(() => new Map(props.version.lessons.map((lesson) => [lesson.id, lesson])))
const unassignedIdeas = computed(() =>
  props.version.unassigned_idea_ids.flatMap((id) => ideasById.value.get(id) ?? []),
)
const hasPlan = computed(() => props.version.chapters.length > 0)
</script>

<template>
  <div class="space-y-8">
    <h3
      v-if="version.title"
      class="text-xl font-semibold text-gray-900 dark:text-white"
      v-html="renderText(version.title)"
    />

    <section v-for="(chapter, index) in version.chapters" :key="chapter.id">
      <h4 class="text-lg font-semibold text-gray-900 dark:text-white">
        {{ index + 1 }}. <span v-html="renderText(chapter.title)" />
      </h4>
      <p
        v-if="chapter.summary"
        class="mt-1 text-sm text-gray-600 dark:text-gray-300"
        v-html="renderText(chapter.summary)"
      />
      <div class="mt-3 space-y-3">
        <SynthesisSectionCard
          v-for="section in chapter.sections"
          :key="section.id"
          :section="section"
          :ideas-by-id="ideasById"
          :lessons-by-id="lessonsById"
          :render-text="renderText"
        />
        <p v-if="chapter.sections.length === 0" class="text-sm text-gray-500 dark:text-gray-400">
          {{ t('synthesis.emptyChapter') }}
        </p>
      </div>
    </section>

    <section v-if="version.unplanned_sections.length > 0">
      <h4 class="text-lg font-semibold text-gray-900 dark:text-white">
        {{
          hasPlan
            ? t('synthesis.unplanned', { count: version.unplanned_sections.length })
            : t('synthesis.groups', { count: version.unplanned_sections.length })
        }}
      </h4>
      <div class="mt-3 space-y-3">
        <SynthesisSectionCard
          v-for="section in version.unplanned_sections"
          :key="section.id"
          :section="section"
          :ideas-by-id="ideasById"
          :lessons-by-id="lessonsById"
          :render-text="renderText"
        />
      </div>
    </section>

    <section v-if="unassignedIdeas.length > 0">
      <h4 class="text-lg font-semibold text-amber-700 dark:text-amber-400">
        {{ t('synthesis.unassigned', { count: unassignedIdeas.length }) }}
      </h4>
      <p class="mb-3 mt-1 text-sm text-gray-600 dark:text-gray-300">{{ t('synthesis.unassignedHint') }}</p>
      <SynthesisIdeaList :ideas="unassignedIdeas" :lessons-by-id="lessonsById" :render-text="renderText" />
    </section>
  </div>
</template>
