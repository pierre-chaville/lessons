<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { synthesesApi } from '@/api/syntheses'
import type { PublishedSynthesisList } from '@/api/types'
import { useSynthesisText } from '@/composables/useSynthesisText'
import { parseApiDateTime } from '@/utils/dateTime'

const emit = defineEmits<{ open: [bookletId: number] }>()

const { t, d } = useI18n()

const list = ref<PublishedSynthesisList | null>(null)
const items = computed(() => list.value?.items ?? null)
const loadFailed = ref(false)
const { renderInline } = useSynthesisText(() => list.value?.hebrew_terms ?? [])

const formatDate = (value: string): string => {
  const date = parseApiDateTime(value)
  return date ? d(date) : ''
}

onMounted(async () => {
  try {
    list.value = await synthesesApi.listPublished()
  } catch {
    loadFailed.value = true
  }
})
</script>

<template>
  <div>
    <h2 class="mb-6 text-xl font-semibold text-gray-900 dark:text-white">{{ t('syntheses.title') }}</h2>
    <p v-if="loadFailed" class="py-8 text-center text-sm text-red-600 dark:text-red-400">
      {{ t('syntheses.loadError') }}
    </p>
    <p v-else-if="!items" class="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
      {{ t('synthesis.loading') }}
    </p>
    <p v-else-if="items.length === 0" class="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
      {{ t('syntheses.empty') }}
    </p>
    <ul v-else class="space-y-3">
      <li v-for="item in items" :key="item.booklet_id">
        <button
          type="button"
          class="w-full rounded-lg border border-gray-200 bg-white p-4 text-left hover:border-indigo-300 dark:border-gray-700 dark:bg-gray-800 dark:hover:border-indigo-500"
          @click="emit('open', item.booklet_id)"
        >
          <span class="block font-medium text-gray-900 dark:text-white" v-html="renderInline(item.title)" />
          <span class="mt-1 block text-xs text-gray-500 dark:text-gray-400">{{ formatDate(item.updated_at) }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>
