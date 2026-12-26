<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Disclosure, DisclosureButton, DisclosurePanel } from '@headlessui/vue'
import { ChevronRightIcon } from '@heroicons/vue/24/outline'
import type { SynthesisIdea, SynthesisSection } from '@/api/types'
import SynthesisIdeaList from './SynthesisIdeaList.vue'

const props = defineProps<{
  section: SynthesisSection
  ideasById: ReadonlyMap<number, SynthesisIdea>
  lessonsById: ReadonlyMap<number, { hashid: string; title: string }>
  /** HTML of a text, with Hebrew terms in the user's display mode. */
  renderText: (text: string) => string
}>()

const { t } = useI18n()

const ideas = computed(() => props.section.idea_ids.flatMap((id) => props.ideasById.get(id) ?? []))
const lessonsCount = computed(() => new Set(ideas.value.map((idea) => idea.lesson_id)).size)
</script>

<template>
  <article class="rounded-lg border border-gray-200 p-4 dark:border-gray-700">
    <h5 class="font-medium text-gray-900 dark:text-white" v-html="renderText(section.title)" />
    <p
      v-if="section.summary"
      class="mt-1 text-sm text-gray-600 dark:text-gray-300"
      v-html="renderText(section.summary)"
    />
    <Disclosure v-slot="{ open }">
      <DisclosureButton
        class="mt-2 inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
      >
        <ChevronRightIcon :class="['h-3.5 w-3.5 transition-transform', open ? 'rotate-90' : '']" />
        {{ t('synthesis.sectionIdeas', { ideas: ideas.length, lessons: lessonsCount }) }}
      </DisclosureButton>
      <DisclosurePanel class="mt-2">
        <SynthesisIdeaList :ideas="ideas" :lessons-by-id="lessonsById" :render-text="renderText" />
      </DisclosurePanel>
    </Disclosure>
  </article>
</template>
