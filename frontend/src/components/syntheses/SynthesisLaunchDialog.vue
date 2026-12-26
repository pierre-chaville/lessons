<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Dialog, DialogPanel, DialogTitle, TransitionChild, TransitionRoot } from '@headlessui/vue'
import type { SynthesisGroupRequest, SynthesisPlanRequest } from '@/api/types'
import type { SynthesisLaunchStep } from '@/utils/synthesisText'

const props = defineProps<{
  open: boolean
  step: SynthesisLaunchStep
  /** Things the user should know before launching. */
  warnings: string[]
  defaultAngle: string
  defaultTargetWords: number
  launching: boolean
}>()

const emit = defineEmits<{
  close: []
  launchGroup: [options: SynthesisGroupRequest]
  launchPlan: [options: SynthesisPlanRequest]
  launchWriting: [useFlex: boolean]
}>()

const { t } = useI18n()

/** An empty number input gives an empty string. */
type NumberInput = number | ''

const angle = ref('')
const targetWords = ref<NumberInput>('')
const minimum = ref<NumberInput>('')
const maximum = ref<NumberInput>('')
const useFlex = ref(true)

watch(
  () => props.open,
  (open) => {
    if (!open) return
    angle.value = props.defaultAngle
    targetWords.value = props.defaultTargetWords
    minimum.value = ''
    maximum.value = ''
  },
)

const rangeError = computed(() => {
  if ((minimum.value === '') !== (maximum.value === '')) return t('synthesis.launch.rangeIncomplete')
  if (minimum.value !== '' && maximum.value !== '' && minimum.value > maximum.value) {
    return t('synthesis.launch.rangeInverted')
  }
  return null
})

const submit = () => {
  if (rangeError.value) return
  const min = minimum.value === '' ? null : minimum.value
  const max = maximum.value === '' ? null : maximum.value
  if (props.step === 'group') {
    emit('launchGroup', {
      angle: angle.value.trim() || null,
      target_words: targetWords.value === '' ? null : targetWords.value,
      min_groups: min,
      max_groups: max,
      use_flex: useFlex.value,
    })
  } else if (props.step === 'plan') {
    emit('launchPlan', { min_chapters: min, max_chapters: max, use_flex: useFlex.value })
  } else {
    emit('launchWriting', useFlex.value)
  }
}

const labelClass = 'block text-sm font-medium text-gray-700 dark:text-gray-300'
const inputClass =
  'mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:ring-2 focus:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100'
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
          <DialogPanel class="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg bg-white p-6 shadow-xl dark:bg-gray-800">
            <DialogTitle class="text-lg font-semibold text-gray-900 dark:text-white">
              {{ t(`synthesis.launch.${step}Title`) }}
            </DialogTitle>
            <p class="mt-1 text-sm text-gray-600 dark:text-gray-400">{{ t(`synthesis.launch.${step}Description`) }}</p>
            <ul
              v-if="warnings.length > 0"
              class="mt-3 list-disc space-y-1 rounded-md bg-amber-100 py-2 pl-7 pr-3 text-sm text-amber-800 dark:bg-amber-900/30 dark:text-amber-200"
            >
              <li v-for="warning in warnings" :key="warning">{{ warning }}</li>
            </ul>

            <form class="mt-4 space-y-4" @submit.prevent="submit">
              <template v-if="step === 'group'">
                <label :class="labelClass">
                  {{ t('synthesis.launch.angle') }}
                  <textarea
                    v-model="angle"
                    rows="3"
                    maxlength="5000"
                    :placeholder="t('synthesis.launch.anglePlaceholder')"
                    :class="inputClass"
                  />
                </label>
                <label :class="labelClass">
                  {{ t('synthesis.launch.targetWords') }}
                  <input v-model.number="targetWords" type="number" min="500" max="200000" :class="inputClass" />
                </label>
              </template>
              <fieldset v-if="step === 'group' || step === 'plan'">
                <legend :class="labelClass">{{ t(`synthesis.launch.${step}Range`) }}</legend>
                <div class="flex items-center gap-3">
                  <input
                    v-model.number="minimum"
                    type="number"
                    min="1"
                    :max="step === 'group' ? 500 : 100"
                    :aria-label="t('synthesis.launch.minimum')"
                    :placeholder="t('synthesis.launch.minimum')"
                    :class="inputClass"
                  />
                  <input
                    v-model.number="maximum"
                    type="number"
                    min="1"
                    :max="step === 'group' ? 500 : 100"
                    :aria-label="t('synthesis.launch.maximum')"
                    :placeholder="t('synthesis.launch.maximum')"
                    :class="inputClass"
                  />
                </div>
                <p v-if="rangeError" class="mt-1 text-xs text-red-600 dark:text-red-400">{{ rangeError }}</p>
                <p v-else class="mt-1 text-xs text-gray-500 dark:text-gray-400">{{ t('synthesis.launch.rangeHint') }}</p>
              </fieldset>
              <label class="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
                <input v-model="useFlex" type="checkbox" class="rounded border-gray-300 text-indigo-600 dark:border-gray-600" />
                {{ t('lessons.useFlexMode') }}
              </label>
              <div class="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  class="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
                  @click="emit('close')"
                >
                  {{ t('synthesis.cancel') }}
                </button>
                <button
                  type="submit"
                  :disabled="launching || !!rangeError"
                  class="rounded-md bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {{ t('synthesis.launch.submit') }}
                </button>
              </div>
            </form>
          </DialogPanel>
        </TransitionChild>
      </div>
    </Dialog>
  </TransitionRoot>
</template>
