<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Disclosure, DisclosureButton, DisclosurePanel } from '@headlessui/vue'
import { ChevronRightIcon, ExclamationTriangleIcon } from '@heroicons/vue/24/outline'
import type { LessonIdea, LessonIdeaParagraph, LessonIdeas } from '@/api/types'

const props = defineProps<{
  ideas: LessonIdeas | null
  loadFailed: boolean
  /** HTML of a markdown text, with Hebrew terms in the user's display mode. */
  renderText: (markdown: string) => string
  /** HTML of a plain text (titles), with Hebrew terms in the user's display mode. */
  renderPlain: (text: string) => string
  /** HTML of a source paragraph: its Hebrew mode can differ from the ideas. */
  renderParagraph: (markdown: string) => string
}>()

const emit = defineEmits<{
  /** Show a paragraph (0-based index) in the edited version. */
  openParagraph: [index: number]
}>()

const { t } = useI18n()

const parts = computed(() =>
  (props.ideas?.parts ?? [])
    .map((part) => ({
      ...part,
      ideas: (props.ideas?.ideas ?? []).filter((idea) => idea.part_index === part.part_index),
    }))
    .filter((part) => part.ideas.length > 0),
)

const paragraphsById = computed(
  () => new Map((props.ideas?.paragraphs ?? []).map((paragraph) => [paragraph.id, paragraph])),
)

const paragraphsOf = (idea: LessonIdea): LessonIdeaParagraph[] =>
  idea.paragraph_ids.flatMap((id) => paragraphsById.value.get(id) ?? [])

/** Types are configured in Preferences ("lecture_texte"): shown as written, without underscores. */
const typeLabel = (idea: LessonIdea): string =>
  idea.idea_type ? idea.idea_type.replace(/_/g, ' ') : t('lessonIdeas.unknownType')
</script>

<template>
  <p v-if="loadFailed && !ideas" class="py-8 text-center text-sm text-red-600 dark:text-red-400">
    {{ t('lessonIdeas.loadFailed') }}
  </p>
  <p v-else-if="!ideas" class="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
    {{ t('lessonIdeas.empty') }}
  </p>

  <div v-else class="space-y-8">
    <div
      v-if="ideas.is_outdated"
      class="flex items-start gap-2 rounded-md bg-amber-100 px-3 py-2 text-sm text-amber-800 dark:bg-amber-900/30 dark:text-amber-200"
    >
      <ExclamationTriangleIcon class="mt-0.5 h-4 w-4 flex-shrink-0" />
      <span>{{ t('lessonIdeas.outdated') }}</span>
    </div>

    <section class="space-y-4 rounded-lg bg-gray-50 p-4 dark:bg-gray-900/30">
      <div v-if="ideas.central_question">
        <h3 class="text-sm font-semibold text-gray-900 dark:text-white">{{ t('lessonIdeas.centralQuestion') }}</h3>
        <div
          class="prose prose-sm mt-1 max-w-none dark:prose-invert"
          v-html="renderText(ideas.central_question)"
        />
      </div>
      <div>
        <h3 class="text-sm font-semibold text-gray-900 dark:text-white">{{ t('lessonIdeas.mainThread') }}</h3>
        <div class="prose prose-sm mt-1 max-w-none dark:prose-invert" v-html="renderText(ideas.main_thread)" />
      </div>
    </section>

    <section v-for="part in parts" :key="part.part_index">
      <h3 class="mb-3 text-lg font-semibold text-gray-900 dark:text-white" v-html="renderPlain(part.title)" />
      <ol class="space-y-4">
        <li
          v-for="idea in part.ideas"
          :key="idea.id"
          class="rounded-lg border border-gray-200 p-4 dark:border-gray-700"
        >
          <div class="flex flex-wrap items-start justify-between gap-2">
            <h4 class="font-medium text-gray-900 dark:text-white">
              {{ idea.position }}. <span v-html="renderPlain(idea.title)" />
            </h4>
            <span
              class="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300"
            >
              {{ typeLabel(idea) }}
            </span>
          </div>

          <div class="prose prose-sm mt-2 max-w-none dark:prose-invert" v-html="renderText(idea.summary)" />

          <blockquote
            v-if="idea.verbatim"
            class="mt-3 border-l-2 border-gray-300 pl-3 text-sm italic text-gray-600 dark:border-gray-600 dark:text-gray-300"
          >
            <span v-html="renderPlain(idea.verbatim)" />
          </blockquote>
          <p
            v-if="!idea.verbatim_found"
            class="mt-1 flex items-center gap-1 text-xs text-amber-700 dark:text-amber-300"
          >
            <ExclamationTriangleIcon class="h-3.5 w-3.5 flex-shrink-0" />
            {{ t('lessonIdeas.verbatimNotFound') }}
          </p>

          <Disclosure v-slot="{ open }">
            <DisclosureButton
              class="mt-3 inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              <ChevronRightIcon :class="['h-3.5 w-3.5 transition-transform', open ? 'rotate-90' : '']" />
              {{ t('lessonIdeas.sourceParagraphs', { ids: idea.paragraph_ids.join(', ') }) }}
            </DisclosureButton>
            <DisclosurePanel class="mt-2 space-y-3">
              <div
                v-for="paragraph in paragraphsOf(idea)"
                :key="paragraph.id"
                class="rounded-md bg-gray-50 p-3 dark:bg-gray-900/30"
              >
                <div class="mb-1 flex items-center justify-between gap-2 text-xs">
                  <span class="font-mono text-gray-500 dark:text-gray-400">{{ paragraph.id }}</span>
                  <!-- Once the text has changed, the position may be another paragraph. -->
                  <button
                    v-if="!ideas.is_outdated"
                    type="button"
                    class="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                    @click="emit('openParagraph', paragraph.index)"
                  >
                    {{ t('lessonIdeas.openInEdited') }}
                  </button>
                </div>
                <div class="prose prose-sm max-w-none dark:prose-invert" v-html="renderParagraph(paragraph.text)" />
              </div>
            </DisclosurePanel>
          </Disclosure>
        </li>
      </ol>
    </section>
  </div>
</template>
