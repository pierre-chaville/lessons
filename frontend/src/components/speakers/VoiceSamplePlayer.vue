<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { PlayIcon } from '@heroicons/vue/24/solid'
import { speakersApi } from '@/api/speakers'
import { useToast } from '@/composables/useToast'

const props = defineProps<{
  speakerId: number
  /** Changes when the sample is replaced, so a stale cached audio is dropped. */
  version: string
}>()

const { t } = useI18n()
const toast = useToast()

const audioUrl = ref<string | null>(null)
const loading = ref(false)

function release() {
  if (audioUrl.value) URL.revokeObjectURL(audioUrl.value)
  audioUrl.value = null
}

// The sample is fetched through the authenticated API client (an <audio src>
// pointing at the backend could not send the token), then played from a blob URL.
async function load() {
  loading.value = true
  try {
    const blob = await speakersApi.voiceSample(props.speakerId)
    release()
    audioUrl.value = URL.createObjectURL(blob)
  } catch {
    toast.error(t('speakers.sampleLoadFailed'))
  } finally {
    loading.value = false
  }
}

watch(() => [props.speakerId, props.version], release)
onBeforeUnmount(release)
</script>

<template>
  <audio v-if="audioUrl" :src="audioUrl" controls autoplay class="h-9 w-full" />
  <button
    v-else
    type="button"
    class="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-2.5 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
    :disabled="loading"
    @click="load"
  >
    <PlayIcon class="h-4 w-4" />
    {{ loading ? t('speakers.sampleLoading') : t('speakers.listen') }}
  </button>
</template>
