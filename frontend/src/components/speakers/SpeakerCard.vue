<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  ChevronDownIcon,
  ChevronUpIcon,
  PencilSquareIcon,
  TrashIcon,
  UserCircleIcon,
} from '@heroicons/vue/24/outline'
import VoiceSamplePlayer from './VoiceSamplePlayer.vue'
import type { Speaker } from '@/api/types'

const props = defineProps<{
  speaker: Speaker
  isFirst: boolean
  isLast: boolean
  canUpdate: boolean
  canDelete: boolean
}>()

const emit = defineEmits<{
  edit: []
  delete: []
  move: [direction: 'up' | 'down']
}>()

const { t, locale } = useI18n()

const sampleInfo = computed(() => {
  const { voice_sample_duration: duration, voice_sample_size: size } = props.speaker
  if (duration == null || size == null) return ''
  const seconds = new Intl.NumberFormat(locale.value, { maximumFractionDigits: 1 }).format(duration)
  const kilobytes = new Intl.NumberFormat(locale.value, { maximumFractionDigits: 0 }).format(size / 1024)
  return t('speakers.sampleInfo', { seconds, kilobytes })
})

const iconButtonClass =
  'rounded-md p-1.5 text-gray-500 hover:bg-gray-100 hover:text-gray-700 disabled:opacity-30 disabled:hover:bg-transparent dark:text-gray-400 dark:hover:bg-gray-700 dark:hover:text-gray-200'
</script>

<template>
  <div class="flex flex-col gap-4 rounded-lg border border-gray-200 bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
    <div class="flex items-start gap-3">
      <UserCircleIcon class="h-10 w-10 flex-shrink-0 text-indigo-500 dark:text-indigo-400" />
      <div class="min-w-0 flex-1">
        <h3 class="truncate text-base font-semibold text-gray-900 dark:text-white" :title="speaker.name">
          {{ speaker.name }}
        </h3>
        <span
          v-if="isFirst"
          class="mt-1 inline-block rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300"
        >
          {{ t('speakers.defaultBadge') }}
        </span>
      </div>
      <div v-if="canUpdate" class="flex flex-col">
        <button
          type="button"
          :class="iconButtonClass"
          :disabled="isFirst"
          :aria-label="t('speakers.moveUp')"
          :title="t('speakers.moveUp')"
          @click="emit('move', 'up')"
        >
          <ChevronUpIcon class="h-4 w-4" />
        </button>
        <button
          type="button"
          :class="iconButtonClass"
          :disabled="isLast"
          :aria-label="t('speakers.moveDown')"
          :title="t('speakers.moveDown')"
          @click="emit('move', 'down')"
        >
          <ChevronDownIcon class="h-4 w-4" />
        </button>
      </div>
    </div>

    <div class="flex-1">
      <p class="mb-2 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-gray-400">
        {{ t('speakers.voiceSample') }}
      </p>
      <template v-if="speaker.has_voice_sample">
        <VoiceSamplePlayer :speaker-id="speaker.id" :version="speaker.updated_at" />
        <p class="mt-1 text-xs text-gray-500 dark:text-gray-400">{{ sampleInfo }}</p>
      </template>
      <p v-else class="text-sm italic text-gray-500 dark:text-gray-400">{{ t('speakers.noSample') }}</p>
    </div>

    <div v-if="canUpdate || canDelete" class="flex justify-end gap-2 border-t border-gray-100 pt-3 dark:border-gray-700">
      <button
        v-if="canUpdate"
        type="button"
        class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm text-gray-700 hover:bg-gray-100 dark:text-gray-200 dark:hover:bg-gray-700"
        @click="emit('edit')"
      >
        <PencilSquareIcon class="h-4 w-4" />
        {{ t('speakers.edit') }}
      </button>
      <button
        v-if="canDelete"
        type="button"
        class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/30"
        @click="emit('delete')"
      >
        <TrashIcon class="h-4 w-4" />
        {{ t('speakers.delete') }}
      </button>
    </div>
  </div>
</template>
