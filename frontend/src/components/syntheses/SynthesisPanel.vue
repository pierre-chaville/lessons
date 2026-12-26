<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { isAxiosError } from 'axios'
import { Tab, TabGroup, TabList } from '@headlessui/vue'
import { ExclamationTriangleIcon } from '@heroicons/vue/24/outline'
import { bookletsApi } from '@/api/booklets'
import { synthesesApi } from '@/api/syntheses'
import type {
  SynthesisExportOptions,
  SynthesisGroupRequest,
  SynthesisPlanRequest,
  SynthesisPlanUpdate,
  SynthesisSection,
  SynthesisSectionTextUpdate,
} from '@/api/types'
import HebrewTermsLayer from '@/components/lessons/HebrewTermsLayer.vue'
import { useBookletSynthesis } from '@/composables/useBookletSynthesis'
import { usePermissions } from '@/composables/usePermissions'
import { useSynthesisText } from '@/composables/useSynthesisText'
import { useToast } from '@/composables/useToast'
import { writingProgress, type SynthesisLaunchStep } from '@/utils/synthesisText'
import SynthesisExportButton from './SynthesisExportButton.vue'
import SynthesisLaunchDialog from './SynthesisLaunchDialog.vue'
import SynthesisLessonsStatus from './SynthesisLessonsStatus.vue'
import SynthesisPlanEditor from './SynthesisPlanEditor.vue'
import SynthesisPlanView from './SynthesisPlanView.vue'
import SynthesisTextPanel from './SynthesisTextPanel.vue'

const props = defineProps<{
  bookletId: number
  /** False when the booklet is ready or archived. */
  editable: boolean
}>()

const { t, d } = useI18n()
const toast = useToast()
const { can } = usePermissions()
const { overview, version, loadFailed, isStepRunning, refresh, selectVersion } = useBookletSynthesis(
  () => props.bookletId,
)
const { termIndex, renderInline } = useSynthesisText(() => version.value?.hebrew_terms ?? [])

/** Views of a version that has a plan. */
const VIEWS = ['plan', 'text'] as const

const launchStep = ref<SynthesisLaunchStep>('group')
/** Section to write again, for the `section` step. */
const launchSection = ref<SynthesisSection | null>(null)
const selectedView = ref(0)
const isLaunchOpen = ref(false)
const isEditing = ref(false)
const busy = ref(false)

const canGenerate = computed(() => can('syntheses', 'generate') && props.editable)
const canUpdate = computed(() => can('syntheses', 'update') && props.editable)
const summary = computed(() => overview.value?.versions.find((item) => item.id === version.value?.id) ?? null)
const hasIdeas = computed(() => overview.value?.lessons.some((lesson) => lesson.ideas_count > 0) ?? false)
const failedTask = computed(() => (overview.value?.task?.status === 'failed' ? overview.value.task : null))

const progress = computed(() => (version.value ? writingProgress(version.value) : { written: 0, total: 0 }))
const missingSections = computed(() => progress.value.total - progress.value.written)
const isTextView = computed(() => progress.value.total > 0 && VIEWS[selectedView.value] === 'text')

const launchWarnings = computed(() => {
  if (launchStep.value === 'plan') {
    return version.value?.chapters.length ? [t('synthesis.launch.planReplaces')] : []
  }
  if (launchStep.value === 'section') {
    if (!launchSection.value?.content) return []
    return [t(launchSection.value.is_edited ? 'synthesis.launch.sectionEdited' : 'synthesis.launch.sectionReplaced')]
  }
  const lessons = overview.value?.lessons ?? []
  const count = (state: string) => lessons.filter((lesson) => lesson.ideas_state === state).length
  const notValidated = lessons.filter((lesson) => !lesson.is_validated).length
  if (launchStep.value !== 'group') {
    return notValidated > 0 ? [t('synthesis.launch.notValidated', { count: notValidated })] : []
  }
  return [
    { key: 'missingIdeas', count: count('missing') },
    { key: 'ideasInProgress', count: count('in_progress') },
    { key: 'outdatedIdeas', count: count('outdated') },
    { key: 'notValidated', count: notValidated },
  ]
    .filter((item) => item.count > 0)
    .map((item) => t(`synthesis.launch.${item.key}`, { count: item.count }))
})

watch(() => props.bookletId, () => { isEditing.value = false })
watch(
  () => version.value?.id,
  () => { selectedView.value = VIEWS.indexOf(progress.value.written > 0 ? 'text' : 'plan') },
)

/** Run an action, then refresh; a conflict means that something changed in the meantime. */
const run = async (action: () => Promise<unknown>, failureKey: string): Promise<boolean> => {
  let isConflict = false
  busy.value = true
  try {
    await action()
    return true
  } catch (error) {
    isConflict = isAxiosError(error) && error.response?.status === 409
    toast.error(t(isConflict ? 'synthesis.errors.conflict' : failureKey))
    return false
  } finally {
    busy.value = false
    void refresh(isConflict)
  }
}

const openLaunch = (step: SynthesisLaunchStep, section: SynthesisSection | null = null) => {
  launchStep.value = step
  launchSection.value = section
  isLaunchOpen.value = true
}

const launchGroup = async (options: SynthesisGroupRequest) => {
  if (await run(() => synthesesApi.launchGrouping(props.bookletId, options), 'synthesis.errors.launch')) {
    isLaunchOpen.value = false
  }
}

const launchPlan = async (options: SynthesisPlanRequest) => {
  const versionId = version.value?.id
  if (versionId == null) return
  if (await run(() => synthesesApi.launchPlan(props.bookletId, versionId, options), 'synthesis.errors.launch')) {
    isLaunchOpen.value = false
  }
}

const launchWriting = async (useFlex: boolean) => {
  const versionId = version.value?.id
  if (versionId == null) return
  let writtenVersionId = versionId
  const launched = await run(async () => {
    const task = await synthesesApi.launchWriting(props.bookletId, versionId, {
      section_id: launchSection.value?.id,
      rewrite_all: launchStep.value === 'rewrite',
      use_flex: useFlex,
    })
    writtenVersionId = Number(task.parameters?.version_id ?? versionId)
  }, 'synthesis.errors.launch')
  if (!launched) return
  isLaunchOpen.value = false
  // Writing everything again creates a new version.
  await selectVersion(writtenVersionId)
  selectedView.value = VIEWS.indexOf('text')
}

const extractIdeas = async (lessonIds: number[]) => {
  const launched = await run(
    () =>
      bookletsApi.launchTasks(props.bookletId, {
        task_types: ['ideas'],
        task_parameters_by_type: { ideas: { use_flex: true } },
        lesson_ids: lessonIds,
      }),
    'synthesis.errors.extract',
  )
  if (launched) toast.success(t('lessons.tasksCreated', { count: lessonIds.length }))
}

const savePlan = async (plan: SynthesisPlanUpdate) => {
  const versionId = version.value?.id
  if (versionId == null) return
  const saved = await run(async () => {
    version.value = await synthesesApi.updatePlan(props.bookletId, versionId, plan)
  }, 'synthesis.errors.save')
  if (saved) isEditing.value = false
}

const saveSection = (sectionId: number, update: SynthesisSectionTextUpdate): Promise<boolean> => {
  const versionId = version.value?.id
  if (versionId == null) return Promise.resolve(false)
  return run(async () => {
    version.value = await synthesesApi.updateSectionText(props.bookletId, versionId, sectionId, update)
  }, 'synthesis.errors.save')
}

const exportVersion = (options: SynthesisExportOptions): Promise<Blob> => {
  const versionId = version.value?.id
  if (versionId == null) return Promise.reject(new Error('No version to export'))
  return synthesesApi.exportVersion(props.bookletId, versionId, options)
}

const makeCurrent = async () => {
  const versionId = version.value?.id
  if (versionId == null) return
  await run(() => synthesesApi.makeCurrent(props.bookletId, versionId), 'synthesis.errors.save')
}

const secondaryButton =
  'rounded-md border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700'
const primaryButton =
  'rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50'
</script>

<template>
  <p v-if="loadFailed && !overview" class="py-8 text-center text-sm text-red-600 dark:text-red-400">
    {{ t('synthesis.errors.load') }}
  </p>
  <p v-else-if="!overview" class="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
    {{ t('synthesis.loading') }}
  </p>

  <div v-else class="space-y-6">
    <SynthesisLessonsStatus
      :lessons="overview.lessons"
      :can-extract="can('tasks', 'create') && editable"
      :busy="busy"
      @extract="extractIdeas"
    />

    <p
      v-if="isStepRunning"
      role="status"
      class="rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-800 dark:bg-indigo-900/20 dark:text-indigo-200"
    >
      {{ t(`synthesis.running.${overview.task?.task_type}`) }}
    </p>
    <div
      v-else-if="failedTask"
      class="flex items-start gap-2 rounded-md bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-900/20 dark:text-red-200"
    >
      <ExclamationTriangleIcon class="mt-0.5 h-4 w-4 flex-shrink-0" />
      <span>{{ t(`synthesis.failed.${failedTask.task_type}`) }}</span>
    </div>

    <div class="flex flex-wrap items-center justify-between gap-3">
      <label v-if="version" class="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
        {{ t('synthesis.version') }}
        <select
          :value="version.id"
          :disabled="isEditing || busy"
          class="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 disabled:opacity-50 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100"
          @change="selectVersion(Number(($event.target as HTMLSelectElement).value))"
        >
          <option v-for="item in overview.versions" :key="item.id" :value="item.id">
            {{ item.version_number }} · {{ d(new Date(`${item.created_at}Z`)) }} ·
            {{
              item.chapters_count > 0
                ? t('synthesis.versionPlan', { chapters: item.chapters_count, sections: item.sections_count })
                : t('synthesis.groups', { count: item.sections_count })
            }}{{ item.is_current ? ` · ${t('synthesis.current')}` : '' }}
          </option>
        </select>
      </label>
      <p v-else class="text-sm text-gray-500 dark:text-gray-400">
        {{ t(hasIdeas ? 'synthesis.empty' : 'synthesis.emptyNoIdeas') }}
      </p>

      <div v-if="!isEditing" class="flex flex-wrap gap-2">
        <SynthesisExportButton
          v-if="version && progress.written > 0"
          :title="version.title"
          :has-hebrew-terms="version.hebrew_terms.length > 0"
          :export-document="exportVersion"
        />
        <button
          v-if="canGenerate && summary && !summary.is_current"
          type="button"
          :class="secondaryButton"
          :disabled="busy || isStepRunning"
          @click="makeCurrent"
        >
          {{ t('synthesis.makeCurrent') }}
        </button>
        <button
          v-if="canUpdate && version"
          type="button"
          :class="secondaryButton"
          :disabled="busy || isStepRunning"
          @click="isEditing = true"
        >
          {{ t('synthesis.edit.open') }}
        </button>
        <button
          v-if="canGenerate"
          type="button"
          :class="version ? secondaryButton : primaryButton"
          :disabled="busy || isStepRunning || !hasIdeas"
          @click="openLaunch('group')"
        >
          {{ t(version ? 'synthesis.regroup' : 'synthesis.group') }}
        </button>
        <button
          v-if="canGenerate && version"
          type="button"
          :class="version.chapters.length > 0 ? secondaryButton : primaryButton"
          :disabled="busy || isStepRunning"
          @click="openLaunch('plan')"
        >
          {{ t(version.chapters.length > 0 ? 'synthesis.replan' : 'synthesis.plan') }}
        </button>
        <button
          v-if="canGenerate && progress.written > 0"
          type="button"
          :class="secondaryButton"
          :disabled="busy || isStepRunning"
          @click="openLaunch('rewrite')"
        >
          {{ t('synthesis.rewrite') }}
        </button>
        <button
          v-if="canGenerate && missingSections > 0"
          type="button"
          :class="primaryButton"
          :disabled="busy || isStepRunning"
          @click="openLaunch('write')"
        >
          {{ progress.written > 0 ? t('synthesis.writeMissing', { count: missingSections }) : t('synthesis.write') }}
        </button>
      </div>
    </div>

    <p v-if="!editable" class="text-xs text-amber-600 dark:text-amber-400">{{ t('synthesis.locked') }}</p>

    <template v-if="version">
      <p
        v-if="summary?.is_outdated"
        class="rounded-md bg-amber-100 px-3 py-2 text-sm text-amber-800 dark:bg-amber-900/30 dark:text-amber-200"
      >
        {{ t('synthesis.outdated') }}
      </p>
      <p v-if="version.angle" class="whitespace-pre-line text-sm text-gray-600 dark:text-gray-300">
        <span class="font-medium">{{ t('synthesis.angle') }}</span> {{ version.angle }}
      </p>
      <SynthesisPlanEditor
        v-if="isEditing"
        :version="version"
        :saving="busy"
        @save="savePlan"
        @cancel="isEditing = false"
      />
      <template v-else>
        <div v-if="progress.total > 0" class="flex flex-wrap items-center gap-4">
          <TabGroup :selected-index="selectedView" @change="selectedView = $event">
            <TabList class="inline-flex rounded-md bg-gray-100 p-1 dark:bg-gray-900/40">
              <Tab
                v-for="view in VIEWS"
                :key="view"
                v-slot="{ selected }"
                class="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
              >
                <span
                  :class="[
                    'block rounded px-3 py-1 text-sm font-medium',
                    selected
                      ? 'bg-white text-gray-900 shadow-sm dark:bg-gray-700 dark:text-white'
                      : 'text-gray-600 dark:text-gray-300',
                  ]"
                >
                  {{ t(`synthesis.views.${view}`) }}
                </span>
              </Tab>
            </TabList>
          </TabGroup>
          <p class="text-sm text-gray-600 dark:text-gray-300">{{ t('synthesis.text.progress', progress) }}</p>
        </div>
        <SynthesisTextPanel
          v-if="isTextView"
          :booklet-id="bookletId"
          :version="version"
          :can-edit="canUpdate"
          :can-write="canGenerate"
          :busy="busy || isStepRunning"
          :save-section="saveSection"
          @rewrite="openLaunch('section', $event)"
        />
        <HebrewTermsLayer v-else :terms="termIndex.byId">
          <SynthesisPlanView :version="version" :render-text="renderInline" />
        </HebrewTermsLayer>
      </template>
    </template>

    <SynthesisLaunchDialog
      :open="isLaunchOpen"
      :step="launchStep"
      :warnings="launchWarnings"
      :default-angle="version?.angle ?? ''"
      :default-target-words="version?.target_words ?? overview.default_target_words"
      :launching="busy"
      @close="isLaunchOpen = false"
      @launch-group="launchGroup"
      @launch-plan="launchPlan"
      @launch-writing="launchWriting"
    />
  </div>
</template>
