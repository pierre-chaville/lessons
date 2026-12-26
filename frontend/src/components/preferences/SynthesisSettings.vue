<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import type { ModelPreset, SynthesisConfig, SynthesisStepConfig, SynthesisStepKey } from '@/api/types'

const props = defineProps<{
  config: SynthesisConfig
  modelPresets: ModelPreset[]
}>()

const emit = defineEmits<{
  update: [config: SynthesisConfig]
  editPrompt: [step: SynthesisStepKey]
}>()

const { t } = useI18n()

const STEPS: readonly SynthesisStepKey[] = ['grouping', 'plan', 'writing']

const updateStep = (step: SynthesisStepKey, patch: Partial<SynthesisStepConfig>) =>
  emit('update', { ...props.config, [step]: { ...props.config[step], ...patch } })

const inputValue = (event: Event): string => (event.target as HTMLInputElement | HTMLSelectElement).value
const presetId = (event: Event): number | null => {
  const value = inputValue(event)
  return value ? Number(value) : null
}

const labelClass = 'block text-sm font-medium text-gray-700 dark:text-gray-300'
const inputClass =
  'mt-1 block w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500 text-sm'
</script>

<template>
  <div class="space-y-8">
    <label :class="labelClass">
      {{ t('preferences.synthesisTargetWords') }}
      <input
        :value="config.target_words"
        type="number"
        min="500"
        max="200000"
        step="500"
        :class="inputClass"
        @change="emit('update', { ...config, target_words: Number(inputValue($event)) || config.target_words })"
      />
      <span class="mt-1 block text-xs font-normal text-gray-500 dark:text-gray-400">
        {{ t('preferences.synthesisTargetWordsDesc') }}
      </span>
    </label>

    <section
      v-for="step in STEPS"
      :key="step"
      class="space-y-3 rounded-md border border-gray-300 bg-gray-50 p-4 dark:border-gray-600 dark:bg-gray-900/30"
    >
      <h3 class="text-sm font-semibold text-gray-900 dark:text-white">{{ t(`preferences.synthesisSteps.${step}`) }}</h3>
      <p class="text-xs text-gray-500 dark:text-gray-400">{{ t(`preferences.synthesisSteps.${step}Desc`) }}</p>
      <div class="grid gap-3 sm:grid-cols-2">
        <label :class="labelClass">
          {{ t('preferences.selectModelPreset') }}
          <select
            :value="config[step].model_preset_id ?? ''"
            :class="inputClass"
            @change="updateStep(step, { model_preset_id: presetId($event) })"
          >
            <option value="">{{ t('preferences.selectModelPreset') }}</option>
            <option v-for="preset in modelPresets" :key="preset.id" :value="preset.id">{{ preset.name }}</option>
          </select>
        </label>
        <label :class="labelClass">
          {{ t('preferences.maxTokens') }}
          <input
            :value="config[step].max_tokens"
            type="number"
            min="256"
            max="200000"
            step="256"
            :class="inputClass"
            @change="updateStep(step, { max_tokens: Number(inputValue($event)) || config[step].max_tokens })"
          />
        </label>
      </div>
      <button
        type="button"
        class="w-full rounded-md border border-gray-300 bg-white px-4 py-3 text-left text-sm hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-700 dark:hover:bg-gray-600/60"
        :title="t('preferences.editPromptWysiwyg')"
        @click="emit('editPrompt', step)"
      >
        <span v-if="config[step].prompt" class="line-clamp-4 whitespace-pre-line text-gray-900 dark:text-gray-100">{{ config[step].prompt }}</span>
        <span v-else class="italic text-gray-500 dark:text-gray-400">{{ t('preferences.emptyPromptClickToEdit') }}</span>
      </button>
    </section>
  </div>
</template>
