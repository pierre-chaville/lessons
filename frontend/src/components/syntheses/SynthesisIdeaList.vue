<script setup lang="ts">
import type { SynthesisIdea } from '@/api/types'

defineProps<{
  ideas: SynthesisIdea[]
  lessonsById: ReadonlyMap<number, { hashid: string; title: string }>
  renderText: (text: string) => string
}>()
</script>

<template>
  <ul class="space-y-2">
    <li v-for="idea in ideas" :key="idea.id" class="rounded-md bg-gray-50 p-3 text-sm dark:bg-gray-900/30">
      <p class="font-medium text-gray-900 dark:text-gray-100" v-html="renderText(idea.title)" />
      <p class="mt-0.5 text-gray-600 dark:text-gray-300" v-html="renderText(idea.summary)" />
      <a
        v-if="lessonsById.get(idea.lesson_id)"
        :href="`/lessons/${lessonsById.get(idea.lesson_id)?.hashid}`"
        target="_blank"
        rel="noopener"
        class="mt-1 inline-block text-xs text-indigo-600 hover:underline dark:text-indigo-400"
      >
        {{ lessonsById.get(idea.lesson_id)?.title }}
      </a>
    </li>
  </ul>
</template>
