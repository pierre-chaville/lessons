<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import axios from 'axios'
import { Dialog, DialogPanel, DialogTitle, TransitionChild, TransitionRoot } from '@headlessui/vue'
import { ExclamationTriangleIcon, MicrophoneIcon } from '@heroicons/vue/24/outline'
import { speakersApi } from '@/api/speakers'
import type { Speaker } from '@/api/types'
import { useToast } from '@/composables/useToast'
import { usePermissions } from '@/composables/usePermissions'
import SpeakerCard from '@/components/speakers/SpeakerCard.vue'
import SpeakerFormDialog from '@/components/speakers/SpeakerFormDialog.vue'
import type { SpeakerFormPayload } from '@/components/speakers/SpeakerFormDialog.vue'

const { t } = useI18n()
const toast = useToast()
const { can } = usePermissions()

const speakers = ref<Speaker[]>([])
const loading = ref(true)
const showForm = ref(false)
const editingSpeaker = ref<Speaker | null>(null)
const isSaving = ref(false)
const deletingSpeaker = ref<Speaker | null>(null)
const isDeleting = ref(false)

/** Backend 422 details for voice samples are plain sentences (too long, unreadable...). */
function errorDetail(error: unknown): string {
  if (axios.isAxiosError(error) && typeof error.response?.data?.detail === 'string') {
    return error.response.data.detail
  }
  return ''
}

async function fetchSpeakers() {
  try {
    loading.value = true
    speakers.value = await speakersApi.list()
  } catch {
    toast.error(t('speakers.fetchFailed'))
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  editingSpeaker.value = null
  showForm.value = true
}

function openEditModal(speaker: Speaker) {
  editingSpeaker.value = speaker
  showForm.value = true
}

function replaceSpeaker(updated: Speaker) {
  const index = speakers.value.findIndex((s) => s.id === updated.id)
  if (index === -1) speakers.value.push(updated)
  else speakers.value[index] = updated
}

async function saveSpeaker(payload: SpeakerFormPayload) {
  isSaving.value = true
  const editing = editingSpeaker.value
  let speaker: Speaker
  try {
    speaker = editing
      ? await speakersApi.update(editing.id, { name: payload.name })
      : await speakersApi.create({ name: payload.name })
    replaceSpeaker(speaker)
  } catch {
    toast.error(t(editing ? 'speakers.updateFailed' : 'speakers.createFailed'))
    isSaving.value = false
    return
  }

  // The speaker is saved; a failing sample upload keeps the dialog open on it.
  try {
    if (payload.file) {
      replaceSpeaker(await speakersApi.uploadVoiceSample(speaker.id, payload.file))
    } else if (payload.removeSample && speaker.has_voice_sample) {
      replaceSpeaker(await speakersApi.deleteVoiceSample(speaker.id))
    }
    showForm.value = false
    toast.success(t('speakers.saved'))
  } catch (error) {
    editingSpeaker.value = speakers.value.find((s) => s.id === speaker.id) ?? speaker
    const detail = errorDetail(error)
    toast.error(detail ? t('speakers.sampleUploadFailedDetail', { detail }) : t('speakers.sampleUploadFailed'))
  } finally {
    isSaving.value = false
  }
}

async function moveSpeaker(speaker: Speaker, direction: 'up' | 'down') {
  try {
    speakers.value = await speakersApi.reorder(speaker.id, direction)
  } catch {
    toast.error(t('speakers.updateFailed'))
  }
}

async function deleteSpeaker() {
  const speaker = deletingSpeaker.value
  if (!speaker) return
  isDeleting.value = true
  try {
    await speakersApi.delete(speaker.id)
    speakers.value = speakers.value.filter((s) => s.id !== speaker.id)
    deletingSpeaker.value = null
  } catch {
    toast.error(t('speakers.deleteFailed'))
  } finally {
    isDeleting.value = false
  }
}

defineExpose({ openCreateModal })

onMounted(fetchSpeakers)
</script>

<template>
  <div>
    <p class="mb-6 text-sm text-gray-600 dark:text-gray-400">{{ t('speakers.intro') }}</p>

    <div v-if="loading" class="py-12 text-center text-gray-500 dark:text-gray-400">
      {{ t('speakers.loading') }}
    </div>

    <div
      v-else-if="speakers.length === 0"
      class="rounded-lg border border-dashed border-gray-300 py-12 text-center dark:border-gray-600"
    >
      <MicrophoneIcon class="mx-auto h-10 w-10 text-gray-400" />
      <p class="mt-2 text-sm text-gray-500 dark:text-gray-400">{{ t('speakers.empty') }}</p>
    </div>

    <div v-else class="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
      <SpeakerCard
        v-for="(speaker, index) in speakers"
        :key="speaker.id"
        :speaker="speaker"
        :is-first="index === 0"
        :is-last="index === speakers.length - 1"
        :can-update="can('speakers', 'update')"
        :can-delete="can('speakers', 'delete')"
        @edit="openEditModal(speaker)"
        @delete="deletingSpeaker = speaker"
        @move="(direction) => moveSpeaker(speaker, direction)"
      />
    </div>

    <SpeakerFormDialog
      :open="showForm"
      :speaker="editingSpeaker"
      :saving="isSaving"
      @close="showForm = false"
      @submit="saveSpeaker"
    />

    <TransitionRoot :show="deletingSpeaker !== null" as="template">
    <Dialog class="relative z-50" @close="deletingSpeaker = null">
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
        <DialogPanel class="w-full max-w-md rounded-lg bg-white p-6 shadow-xl dark:bg-gray-800">
          <div class="flex items-start gap-3">
            <ExclamationTriangleIcon class="h-6 w-6 flex-shrink-0 text-red-600" />
            <div>
              <DialogTitle class="text-lg font-semibold text-gray-900 dark:text-white">
                {{ t('speakers.deleteConfirmTitle', { name: deletingSpeaker?.name ?? '' }) }}
              </DialogTitle>
              <p class="mt-2 text-sm text-gray-600 dark:text-gray-400">{{ t('speakers.deleteConfirmMessage') }}</p>
            </div>
          </div>
          <div class="mt-6 flex justify-end gap-2">
            <button
              type="button"
              class="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-700 dark:border-gray-600 dark:text-gray-300"
              @click="deletingSpeaker = null"
            >
              {{ t('speakers.cancel') }}
            </button>
            <button
              type="button"
              class="rounded-md bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-500 disabled:opacity-50"
              :disabled="isDeleting"
              @click="deleteSpeaker"
            >
              {{ isDeleting ? t('speakers.deleting') : t('speakers.delete') }}
            </button>
          </div>
        </DialogPanel>
        </TransitionChild>
      </div>
    </Dialog>
    </TransitionRoot>
  </div>
</template>
