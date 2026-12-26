<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import type { IdeaPromptConfig, IdeasConfig, IdeaTypeConfig, ModelPreset } from '@/api/types'

const props = defineProps<{
  config: IdeasConfig
  modelPresets: ModelPreset[]
}>()

const emit = defineEmits<{
  update: [config: IdeasConfig]
  editPrompt: [index: number]
}>()

const { t } = useI18n()

const DEFAULT_MAX_TOKENS = 16000

const setPrompts = (prompts: IdeaPromptConfig[]) => emit('update', { ...props.config, prompts })
const setTypes = (idea_types: IdeaTypeConfig[]) => emit('update', { ...props.config, idea_types })

const updateItem = <T,>(items: T[], index: number, patch: Partial<T>): T[] =>
  items.map((item, i) => (i === index ? { ...item, ...patch } : item))
const removeItem = <T,>(items: T[], index: number): T[] => items.filter((_, i) => i !== index)
const moveItem = <T,>(items: T[], index: number, offset: -1 | 1): T[] => {
  const moved = [...items]
  const [item] = moved.splice(index, 1)
  moved.splice(index + offset, 0, item)
  return moved
}

const inputValue = (event: Event): string => (event.target as HTMLInputElement | HTMLSelectElement).value
const presetId = (event: Event): number | null => {
  const value = inputValue(event)
  return value ? Number(value) : null
}

const inputClass =
  'px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500 text-sm'
const addClass =
  'px-3 py-1 text-xs font-medium text-indigo-600 dark:text-indigo-400 border border-indigo-300 dark:border-indigo-600 rounded-md hover:bg-indigo-50 dark:hover:bg-indigo-900/20 transition-colors'
const moveClass =
  'px-2 py-2 text-xs font-medium text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-md transition-colors disabled:opacity-40 disabled:cursor-not-allowed'
const removeClass =
  'px-3 py-2 text-xs font-medium text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-md transition-colors'
</script>

<template>
  <div class="space-y-8">
    <section>
      <div class="mb-2 flex items-center justify-between">
        <h3 class="text-sm font-medium text-gray-700 dark:text-gray-300">{{ t('preferences.ideasPrompts') }}</h3>
        <button
          type="button"
          :class="addClass"
          @click="setPrompts([...config.prompts, { name: '', text: '', model_preset_id: null, max_tokens: DEFAULT_MAX_TOKENS }])"
        >
          + {{ t('preferences.addPrompt') }}
        </button>
      </div>
      <div class="space-y-4">
        <div
          v-for="(prompt, index) in config.prompts"
          :key="index"
          class="space-y-3 rounded-md border border-gray-300 bg-gray-50 p-4 dark:border-gray-600 dark:bg-gray-900/30"
        >
          <div class="flex flex-wrap items-center gap-3">
            <input
              :value="prompt.name"
              type="text"
              :aria-label="t('preferences.promptName')"
              :placeholder="t('preferences.promptName')"
              :class="[inputClass, 'flex-1 font-medium']"
              @input="setPrompts(updateItem(config.prompts, index, { name: inputValue($event) }))"
            />
            <select
              :value="prompt.model_preset_id ?? ''"
              :aria-label="t('preferences.selectModelPreset')"
              :class="[inputClass, 'min-w-52']"
              @change="setPrompts(updateItem(config.prompts, index, { model_preset_id: presetId($event) }))"
            >
              <option value="">{{ t('preferences.selectModelPreset') }}</option>
              <option v-for="preset in modelPresets" :key="preset.id" :value="preset.id">{{ preset.name }}</option>
            </select>
            <button
              type="button"
              :class="moveClass"
              :disabled="index === 0"
              :aria-label="t('preferences.moveUp')"
              @click="setPrompts(moveItem(config.prompts, index, -1))"
            >
              ↑
            </button>
            <button
              type="button"
              :class="moveClass"
              :disabled="index === config.prompts.length - 1"
              :aria-label="t('preferences.moveDown')"
              @click="setPrompts(moveItem(config.prompts, index, 1))"
            >
              ↓
            </button>
            <button
              v-if="config.prompts.length > 1"
              type="button"
              :class="removeClass"
              @click="setPrompts(removeItem(config.prompts, index))"
            >
              {{ t('preferences.remove') }}
            </button>
          </div>

          <button
            type="button"
            class="w-full rounded-md border border-gray-300 bg-white px-4 py-3 text-left text-sm hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-700 dark:hover:bg-gray-600/60"
            :title="t('preferences.editPromptWysiwyg')"
            @click="emit('editPrompt', index)"
          >
            <span v-if="prompt.text" class="line-clamp-4 whitespace-pre-line text-gray-900 dark:text-gray-100">{{ prompt.text }}</span>
            <span v-else class="italic text-gray-500 dark:text-gray-400">{{ t('preferences.emptyPromptClickToEdit') }}</span>
          </button>

          <label class="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {{ t('preferences.maxTokens') }}
            <input
              :value="prompt.max_tokens"
              type="number"
              min="256"
              max="200000"
              step="256"
              :class="[inputClass, 'mt-1 block w-full']"
              @change="setPrompts(updateItem(config.prompts, index, { max_tokens: Number(inputValue($event)) || DEFAULT_MAX_TOKENS }))"
            />
          </label>
        </div>
      </div>
      <p class="mt-2 text-xs text-gray-500 dark:text-gray-400">{{ t('preferences.ideasPromptsDesc') }}</p>
    </section>

    <section>
      <div class="mb-2 flex items-center justify-between">
        <h3 class="text-sm font-medium text-gray-700 dark:text-gray-300">{{ t('preferences.ideaTypes') }}</h3>
        <button
          type="button"
          :class="addClass"
          @click="setTypes([...config.idea_types, { name: '', description: '', summary_size: '' }])"
        >
          + {{ t('preferences.addType') }}
        </button>
      </div>
      <p class="mb-3 text-xs text-gray-500 dark:text-gray-400">{{ t('preferences.ideaTypesDesc') }}</p>
      <div class="space-y-2">
        <div v-for="(type, index) in config.idea_types" :key="index" class="flex flex-wrap items-center gap-2">
          <input
            :value="type.name"
            type="text"
            :aria-label="t('preferences.ideaTypeName')"
            :placeholder="t('preferences.ideaTypeName')"
            :class="[inputClass, 'w-56']"
            @input="setTypes(updateItem(config.idea_types, index, { name: inputValue($event) }))"
          />
          <input
            :value="type.description"
            type="text"
            :aria-label="t('preferences.ideaTypeDescription')"
            :placeholder="t('preferences.ideaTypeDescription')"
            :class="[inputClass, 'min-w-64 flex-1']"
            @input="setTypes(updateItem(config.idea_types, index, { description: inputValue($event) }))"
          />
          <input
            :value="type.summary_size"
            type="text"
            :aria-label="t('preferences.ideaTypeSummarySize')"
            :placeholder="t('preferences.ideaTypeSummarySize')"
            :class="[inputClass, 'w-40']"
            @input="setTypes(updateItem(config.idea_types, index, { summary_size: inputValue($event) }))"
          />
          <button
            v-if="config.idea_types.length > 1"
            type="button"
            :class="removeClass"
            @click="setTypes(removeItem(config.idea_types, index))"
          >
            {{ t('preferences.remove') }}
          </button>
        </div>
      </div>
    </section>
  </div>
</template>
