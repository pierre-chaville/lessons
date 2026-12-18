<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Dialog, DialogPanel, DialogTitle, TransitionChild, TransitionRoot } from '@headlessui/vue'
import { CheckIcon, XMarkIcon } from '@heroicons/vue/24/outline'
import type { Speaker } from '@/api/types'

export interface SpeakerFormPayload {
  name: string
  /** New voice sample to upload, if any. */
  file: File | null
  /** Remove the current voice sample (ignored when a new file is given). */
  removeSample: boolean
}

// Mirrors the backend limit (services/speakers.py); duration is checked server-side.
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024

const props = defineProps<{
  open: boolean
  /** Speaker being edited; null to create a new one. */
  speaker: Speaker | null
  saving: boolean
}>()

const emit = defineEmits<{
  close: []
  submit: [payload: SpeakerFormPayload]
}>()

const { t } = useI18n()

const name = ref('')
const file = ref<File | null>(null)
const removeSample = ref(false)
const nameError = ref('')
const fileError = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

const hasCurrentSample = computed(() => !!props.speaker?.has_voice_sample && !removeSample.value)

function onFileChange(event: Event) {
  const selected = (event.target as HTMLInputElement).files?.[0] ?? null
  fileError.value = ''
  if (selected && !selected.type.startsWith('audio/')) {
    fileError.value = t('speakers.sampleNotAudio')
  } else if (selected && selected.size > MAX_UPLOAD_BYTES) {
    fileError.value = t('speakers.sampleTooLarge')
  }
  file.value = fileError.value ? null : selected
  if (fileError.value && fileInput.value) fileInput.value.value = ''
}

function clearFile() {
  file.value = null
  if (fileInput.value) fileInput.value.value = ''
}

function submit() {
  const trimmed = name.value.trim()
  if (!trimmed) {
    nameError.value = t('speakers.nameRequired')
    return
  }
  nameError.value = ''
  emit('submit', { name: trimmed, file: file.value, removeSample: removeSample.value })
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    name.value = props.speaker?.name ?? ''
    file.value = null
    removeSample.value = false
    nameError.value = ''
    fileError.value = ''
  },
  { immediate: true },
)

const inputClass =
  'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100'
const labelClass = 'mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300'
</script>

<template>
  <TransitionRoot :show="open" as="template">
    <Dialog class="relative z-50" @close="emit('close')">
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
          <DialogPanel class="w-full max-w-md rounded-lg bg-white shadow-xl dark:bg-gray-800">
            <DialogTitle class="px-6 pt-6 text-lg font-semibold text-gray-900 dark:text-white">
              {{ speaker ? t('speakers.editTitle') : t('speakers.createTitle') }}
            </DialogTitle>

            <form @submit.prevent="submit">
              <div class="space-y-4 px-6 py-4">
                <div>
                  <label :class="labelClass" for="speaker-name">{{ t('speakers.name') }} *</label>
                  <input
                    id="speaker-name"
                    v-model="name"
                    :class="inputClass"
                    :placeholder="t('speakers.namePlaceholder')"
                  />
                  <p v-if="nameError" class="mt-1 text-xs text-red-600 dark:text-red-400">{{ nameError }}</p>
                </div>

                <div>
                  <label :class="labelClass" for="speaker-sample">{{ t('speakers.voiceSample') }}</label>
                  <div
                    v-if="hasCurrentSample && !file"
                    class="mb-2 flex items-center justify-between rounded-md bg-gray-50 px-3 py-2 text-sm text-gray-700 dark:bg-gray-900 dark:text-gray-300"
                  >
                    <span>{{ t('speakers.currentSample') }}</span>
                    <button
                      type="button"
                      class="text-sm text-red-600 hover:underline dark:text-red-400"
                      @click="removeSample = true"
                    >
                      {{ t('speakers.removeSample') }}
                    </button>
                  </div>
                  <p
                    v-else-if="speaker?.has_voice_sample && removeSample && !file"
                    class="mb-2 flex items-center justify-between rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300"
                  >
                    <span>{{ t('speakers.sampleWillBeRemoved') }}</span>
                    <button type="button" class="text-sm hover:underline" @click="removeSample = false">
                      {{ t('speakers.undo') }}
                    </button>
                  </p>
                  <div class="flex items-center gap-2">
                    <input
                      id="speaker-sample"
                      ref="fileInput"
                      type="file"
                      accept="audio/*"
                      class="block w-full text-sm text-gray-700 file:mr-3 file:rounded-md file:border-0 file:bg-indigo-50 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-indigo-700 hover:file:bg-indigo-100 dark:text-gray-300 dark:file:bg-indigo-900/40 dark:file:text-indigo-300"
                      @change="onFileChange"
                    />
                    <button
                      v-if="file"
                      type="button"
                      class="rounded-md p-1 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700"
                      :aria-label="t('speakers.clearFile')"
                      @click="clearFile"
                    >
                      <XMarkIcon class="h-4 w-4" />
                    </button>
                  </div>
                  <p v-if="fileError" class="mt-1 text-xs text-red-600 dark:text-red-400">{{ fileError }}</p>
                  <p v-else class="mt-1 text-xs text-gray-500 dark:text-gray-400">{{ t('speakers.sampleHint') }}</p>
                </div>
              </div>

              <div class="flex justify-end gap-2 border-t border-gray-200 px-6 py-4 dark:border-gray-700">
                <button
                  type="button"
                  class="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-700 dark:border-gray-600 dark:text-gray-300"
                  @click="emit('close')"
                >
                  {{ t('speakers.cancel') }}
                </button>
                <button
                  type="submit"
                  class="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                  :disabled="saving"
                >
                  <CheckIcon class="h-4 w-4" />
                  {{ saving ? t('speakers.saving') : speaker ? t('speakers.save') : t('speakers.create') }}
                </button>
              </div>
            </form>
          </DialogPanel>
        </TransitionChild>
      </div>
    </Dialog>
  </TransitionRoot>
</template>
