<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Tab, TabGroup, TabList } from '@headlessui/vue'
import {
  ArrowDownTrayIcon,
  ArrowUpTrayIcon,
  ArrowTopRightOnSquareIcon,
  CheckCircleIcon,
  ExclamationTriangleIcon,
  ClockIcon,
  CogIcon,
  DocumentTextIcon,
  PlusIcon,
  PencilIcon,
  TrashIcon,
} from '@heroicons/vue/24/outline'
import { bookletsApi } from '@/api/booklets'
import { lessonsApi } from '@/api/lessons'
import { coursesApi } from '@/api/courses'
import { configApi } from '@/api/config'
import type {
  BookletDetail,
  BookletStatus,
  BookletType,
  LessonListItem,
  CourseTreeNode,
  BookletItem,
  NamedPrompt,
  AppConfig,
} from '@/api/types'
import CourseTreeItem from '@/components/CourseTreeItem.vue'
import BookletDocumentModal from '@/components/BookletDocumentModal.vue'
import SynthesisPanel from '@/components/syntheses/SynthesisPanel.vue'
import { useToast } from '@/composables/useToast'
import { usePermissions } from '@/composables/usePermissions'

const props = defineProps<{
  bookletId: number | null
}>()

const emit = defineEmits<{
  (e: 'back'): void
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { can, role } = usePermissions()
const loading = ref(false)
const mutating = ref(false)
const showBookletExportModal = ref(false)
const isSubmittingBookletExport = ref(false)
const isExportingItemsCsv = ref(false)
const isImportingItemsCsv = ref(false)
const detail = ref<BookletDetail | null>(null)
const allLessons = ref<LessonListItem[]>([])
const courseTree = ref<CourseTreeNode[]>([])
const loadingPicker = ref(false)
const expandedCourses = ref<Set<number>>(new Set())
const showAddModal = ref(false)
const showAddChapterModal = ref(false)
const showEditBookletModal = ref(false)
const showProcessModal = ref(false)
const editingChapterItemId = ref<number | null>(null)
const selectedCourseNode = ref<CourseTreeNode | null>(null)
const draggingItemId = ref<number | null>(null)
const dragOverItemId = ref<number | null>(null)
const isLaunchingTasks = ref(false)
const itemsCsvInput = ref<HTMLInputElement | null>(null)

const selectedProcesses = ref({
  transcribe: false,
  correct: false,
  edition: false,
  extraction: false,
  sources: false,
  summary: false,
  ideas: false,
  brief: false,
})

const availableTranscribePrompts = ref<NamedPrompt[]>([])
const availableSummaryPrompts = ref<NamedPrompt[]>([])
const availableIdeasPrompts = ref<NamedPrompt[]>([])
const availableCorrectionPrompts = ref<NamedPrompt[]>([])
const availableEditionPrompts = ref<NamedPrompt[]>([])
const availableExtractionPrompts = ref<NamedPrompt[]>([])
const availableSourcesPrompts = ref<NamedPrompt[]>([])

const selectedTranscribePrompt = ref('')
const selectedSummaryPrompt = ref('')
const selectedIdeasPrompt = ref('')
const selectedCorrectionPrompt = ref('')
const selectedEditionPrompt = ref('')
const selectedExtractionPrompt = ref('')
const selectedSourcesPrompt = ref('')
const useFlexMode = ref(true)
const chapterForm = ref({
  chapter_title: '',
  chapter_subtitle: '',
  chapter_body: '',
  chapter_starts_new_page: true,
})
const chapterModalIsEditing = computed(() => editingChapterItemId.value != null)
const chapterModalReadOnly = computed(() => !isDraft.value)
const bookletForm = ref({
  title: '',
  subtitle: '',
  description: '',
  status: 'draft' as BookletStatus,
  booklet_type: 'collection' as BookletType,
})

/** Tabs of a synthesis booklet; a collection only has its composition. */
const BOOKLET_TABS = ['composition', 'synthesis'] as const
const selectedTab = ref(0)
const hasSynthesis = computed(() => detail.value?.booklet_type === 'synthesis' && can('syntheses', 'read'))
const activeTab = computed(() => (hasSynthesis.value ? BOOKLET_TABS[selectedTab.value] : 'composition'))

const statusClass = (status: string) => {
  if (status === 'ready') return 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'
  if (status === 'archived') return 'bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-300'
  return 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
}

const loadDetail = async () => {
  if (!props.bookletId) return
  try {
    loading.value = true
    const response = await bookletsApi.get(props.bookletId)
    if (!response.items || response.items.length === 0) {
      response.items = response.lessons.map((lesson) => ({
        ...lesson,
        item_type: 'lesson',
        lesson_id: lesson.lesson_id,
        chapter_title: null,
        chapter_subtitle: null,
        chapter_body: null,
        chapter_starts_new_page: true,
      }))
    }
    detail.value = response
  } finally {
    loading.value = false
  }
}

const loadLessons = async () => {
  allLessons.value = await lessonsApi.list()
}

const loadCourseTree = async () => {
  courseTree.value = await coursesApi.tree()
  const nextExpanded = new Set<number>()
  const expandAll = (nodes: CourseTreeNode[]) => {
    for (const node of nodes) {
      if (node.children.length > 0) {
        nextExpanded.add(node.id)
      }
      expandAll(node.children)
    }
  }
  expandAll(courseTree.value)
  nextExpanded.add(-1) // uncategorized group
  expandedCourses.value = nextExpanded
}

const orderedItems = computed(() => {
  if (!detail.value) return []
  return [...detail.value.items].sort((a, b) => a.position - b.position)
})

const coursePathById = computed(() => {
  const map = new Map<number, string>()
  const walk = (nodes: CourseTreeNode[], ancestors: string[] = []) => {
    for (const node of nodes) {
      const nextAncestors = [...ancestors, node.name]
      map.set(node.id, nextAncestors.join(' / '))
      if (node.children.length > 0) {
        walk(node.children, nextAncestors)
      }
    }
  }
  walk(courseTree.value)
  return map
})

const lessonById = computed(() => {
  const map = new Map<number, LessonListItem>()
  for (const lesson of allLessons.value) {
    map.set(lesson.id, lesson)
  }
  return map
})

const getLessonCoursePath = (lesson: LessonListItem | undefined): string => {
  const courseId = lesson?.course?.id
  if (courseId == null) return t('booklets.uncategorizedLessons')
  return coursePathById.value.get(courseId) || lesson?.course?.name || t('booklets.uncategorizedLessons')
}

const getItemLessonMetadata = (item: BookletItem): { coursePath: string; date: string } | null => {
  if (item.item_type !== 'lesson' || item.lesson_id == null) return null
  const lesson = lessonById.value.get(item.lesson_id)
  if (!lesson) return null
  return {
    coursePath: getLessonCoursePath(lesson),
    date: formatDate(lesson.date),
  }
}

const getItemLessonMetadataText = (item: BookletItem): string | null => {
  const metadata = getItemLessonMetadata(item)
  if (!metadata) return null
  return `${metadata.coursePath} · ${metadata.date}`
}

const selectedLessonIds = computed(
  () =>
    new Set(
      orderedItems.value
        .filter((i) => i.item_type === 'lesson' && i.lesson_id != null)
        .map((l) => l.lesson_id as number),
    ),
)

const availableLessons = computed(() => {
  return allLessons.value.filter((l) => !selectedLessonIds.value.has(l.id))
})

const isDraft = computed(() => detail.value?.status === 'draft')
const isArchived = computed(() => detail.value?.status === 'archived')
const canOpenEditBookletModal = computed(() => isDraft.value || isArchived.value)
const canEditBookletMetadata = computed(() => isDraft.value)
const isAdmin = computed(() => role.value === 'admin')
const bookletStatusOptions = computed<BookletStatus[]>(() => {
  if (isAdmin.value) return ['draft', 'ready', 'archived']
  // Keep archived visible when currently selected, but non-admin users cannot set it.
  if (detail.value?.status === 'archived') return ['archived', 'draft', 'ready']
  return ['draft', 'ready']
})
const unvalidatedIncludedLessonIds = computed<number[]>(() =>
  orderedItems.value
    .filter((item) => item.item_type === 'lesson' && item.is_included && item.lesson_id != null)
    .filter((item) => item.lesson_status !== 'validated')
    .map((item) => item.lesson_id as number),
)
const canSetReady = computed(() => unvalidatedIncludedLessonIds.value.length === 0)

const addLesson = async (lessonId: number) => {
  if (!props.bookletId) return
  try {
    mutating.value = true
    await bookletsApi.addLesson(props.bookletId, lessonId)
    await loadDetail()
  } finally {
    mutating.value = false
  }
}

const toggleCourse = (courseId: number) => {
  const next = new Set(expandedCourses.value)
  if (next.has(courseId)) next.delete(courseId)
  else next.add(courseId)
  expandedCourses.value = next
}

const collectDescendantIds = (node: CourseTreeNode): number[] => {
  const ids = [node.id]
  for (const child of node.children) {
    ids.push(...collectDescendantIds(child))
  }
  return ids
}

const selectCourseNode = (node: CourseTreeNode) => {
  if (selectedCourseNode.value?.id === node.id) {
    selectedCourseNode.value = null
  } else {
    selectedCourseNode.value = node
  }
}

const modalLessons = computed(() => {
  const source = [...allLessons.value]
  if (selectedCourseNode.value) {
    const ids = new Set(collectDescendantIds(selectedCourseNode.value))
    return source
      .filter((lesson) => {
        const cid = lesson.course?.id ?? lesson.course_id
        return cid != null && ids.has(cid)
      })
      .sort((a, b) => (a.title ?? '').localeCompare(b.title ?? ''))
  }
  return source.sort((a, b) => (a.title ?? '').localeCompare(b.title ?? ''))
})

const modalAvailableLessons = computed(() => {
  return modalLessons.value.filter((lesson) => !selectedLessonIds.value.has(lesson.id))
})

const openAddModal = () => {
  selectedCourseNode.value = null
  showAddModal.value = true
}

const openAddChapterModal = () => {
  editingChapterItemId.value = null
  chapterForm.value = {
    chapter_title: '',
    chapter_subtitle: '',
    chapter_body: '',
    chapter_starts_new_page: true,
  }
  showAddChapterModal.value = true
}

const openEditChapterModal = (item: BookletItem) => {
  if (item.item_type !== 'chapter') return
  editingChapterItemId.value = item.id
  chapterForm.value = {
    chapter_title: item.chapter_title ?? '',
    chapter_subtitle: item.chapter_subtitle ?? '',
    chapter_body: item.chapter_body ?? '',
    chapter_starts_new_page: item.chapter_starts_new_page,
  }
  showAddChapterModal.value = true
}

const closeAddModal = () => {
  if (mutating.value) return
  showAddModal.value = false
}

const addModalAvailableLessons = async () => {
  if (!props.bookletId || modalAvailableLessons.value.length === 0) return
  const bookletId = props.bookletId
  const lessonsToAdd = [...modalAvailableLessons.value]
  try {
    mutating.value = true
    for (const lesson of lessonsToAdd) {
      await bookletsApi.addLesson(bookletId, lesson.id)
    }
    await loadDetail()
  } finally {
    mutating.value = false
  }
}

const closeAddChapterModal = () => {
  if (mutating.value) return
  showAddChapterModal.value = false
  editingChapterItemId.value = null
}

const openEditBookletModal = () => {
  if (!detail.value) return
  bookletForm.value = {
    title: detail.value.title || '',
    subtitle: detail.value.subtitle || '',
    description: detail.value.description || '',
    status: (detail.value.status as BookletStatus) || 'draft',
    booklet_type: detail.value.booklet_type,
  }
  showEditBookletModal.value = true
}

const closeEditBookletModal = () => {
  if (mutating.value) return
  showEditBookletModal.value = false
}

const saveBookletMeta = async () => {
  if (!props.bookletId || !detail.value) return
  if (!bookletForm.value.title.trim()) return
  if (bookletForm.value.status === 'ready' && !canSetReady.value) {
    toast.error(t('booklets.validation.readyRequiresValidatedLessons'))
    return
  }
  try {
    mutating.value = true
    if (canEditBookletMetadata.value) {
      await bookletsApi.update(props.bookletId, {
        title: bookletForm.value.title.trim(),
        booklet_type: bookletForm.value.booklet_type,
        subtitle: bookletForm.value.subtitle.trim() || null,
        description: bookletForm.value.description.trim() || null,
      })
    }
    if (bookletForm.value.status !== detail.value.status) {
      await bookletsApi.changeStatus(props.bookletId, bookletForm.value.status)
    }
    await loadDetail()
    showEditBookletModal.value = false
  } catch (e: any) {
    const detailMessage =
      e?.response?.data?.detail?.message ||
      e?.response?.data?.detail ||
      t('lessons.tasksCreationFailed')
    toast.error(String(detailMessage))
  } finally {
    mutating.value = false
  }
}

const deleteBooklet = async () => {
  if (!props.bookletId) return
  if (!window.confirm(t('booklets.deleteConfirm'))) return
  try {
    mutating.value = true
    await bookletsApi.delete(props.bookletId)
    emit('back')
  } finally {
    mutating.value = false
  }
}

type BookletExportFormat = 'md' | 'docx' | 'pdf'
type BookletExportField =
  | 'date'
  | 'hebrew_year'
  | 'duration'
  | 'course_name'
  | 'themes'
  | 'brief'
  | 'summary'
  | 'edited_version'
type BookletExportPreferences = {
  format: BookletExportFormat
  includeFields: BookletExportField[]
  includeTableOfContents: boolean
}

const BOOKLET_EXPORT_PREFERENCES_STORAGE_KEY = 'booklet-export-preferences'

const loadBookletExportPreferences = (): BookletExportPreferences => {
  const fallback: BookletExportPreferences = {
    format: 'docx',
    includeFields: ['date', 'duration', 'course_name', 'themes', 'brief', 'summary'],
    includeTableOfContents: true,
  }
  try {
    const raw = window.localStorage.getItem(BOOKLET_EXPORT_PREFERENCES_STORAGE_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw) as Partial<BookletExportPreferences>
    const format = parsed.format === 'md' || parsed.format === 'docx' || parsed.format === 'pdf'
      ? parsed.format
      : fallback.format
    const includeFields = Array.isArray(parsed.includeFields)
      ? parsed.includeFields.filter(
          (value): value is BookletExportField =>
            value === 'date'
            || value === 'hebrew_year'
            || value === 'duration'
            || value === 'course_name'
            || value === 'themes'
            || value === 'brief'
            || value === 'summary'
            || value === 'edited_version',
        )
      : fallback.includeFields
    const includeTableOfContents =
      typeof parsed.includeTableOfContents === 'boolean'
        ? parsed.includeTableOfContents
        : fallback.includeTableOfContents
    return { format, includeFields, includeTableOfContents }
  } catch {
    return fallback
  }
}

const saveBookletExportPreferences = (preferences: BookletExportPreferences) => {
  window.localStorage.setItem(BOOKLET_EXPORT_PREFERENCES_STORAGE_KEY, JSON.stringify(preferences))
}

const bookletExportPreferences = ref<BookletExportPreferences>(loadBookletExportPreferences())

const triggerBookletDownload = (blob: Blob, filename: string) => {
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

const exportItemsCsv = async () => {
  if (!props.bookletId || isExportingItemsCsv.value) return
  try {
    isExportingItemsCsv.value = true
    const blob = await bookletsApi.exportItemsCsv(props.bookletId)
    const safeTitle = slugifyFilenamePart(detail.value?.title)
    triggerBookletDownload(blob, `${safeTitle}-items.csv`)
  } catch {
    toast.error(t('booklets.itemsCsvExportFailed'))
  } finally {
    isExportingItemsCsv.value = false
  }
}

const openItemsCsvImportPicker = () => {
  if (!isDraft.value || mutating.value || isImportingItemsCsv.value) return
  itemsCsvInput.value?.click()
}

const handleItemsCsvImport = async (event: Event) => {
  const input = event.target as HTMLInputElement
  const selectedFile = input.files?.[0]
  input.value = ''
  if (!props.bookletId || !selectedFile) return
  try {
    isImportingItemsCsv.value = true
    const result = await bookletsApi.importItemsCsv(props.bookletId, selectedFile)
    await loadDetail()
    toast.success(t('booklets.itemsCsvImportSuccess', { count: result.imported_count }))
  } catch (e: any) {
    const detailMessage =
      e?.response?.data?.detail?.message ||
      e?.response?.data?.detail ||
      t('booklets.itemsCsvImportFailed')
    toast.error(String(detailMessage))
  } finally {
    isImportingItemsCsv.value = false
  }
}

const slugifyFilenamePart = (value: string | null | undefined): string => {
  const text = (value ?? '').trim().toLowerCase()
  if (!text) return 'booklet'
  const normalized = text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
  return normalized || 'booklet'
}

const openBookletExportModal = () => {
  showBookletExportModal.value = true
}

const closeBookletExportModal = () => {
  if (isSubmittingBookletExport.value) return
  showBookletExportModal.value = false
}

const handleBookletExport = async (payload: {
  format: BookletExportFormat
  includeFields: string[]
  includeTableOfContents: boolean
}) => {
  if (!props.bookletId || !detail.value || isSubmittingBookletExport.value) return
  try {
    isSubmittingBookletExport.value = true
    const normalizedFields = payload.includeFields.filter(
      (value): value is BookletExportField =>
        value === 'date'
        || value === 'hebrew_year'
        || value === 'duration'
        || value === 'course_name'
        || value === 'themes'
        || value === 'brief'
        || value === 'summary'
        || value === 'edited_version',
    )
    const updatedPreferences: BookletExportPreferences = {
      format: payload.format,
      includeFields: normalizedFields,
      includeTableOfContents: payload.includeTableOfContents,
    }
    bookletExportPreferences.value = updatedPreferences
    saveBookletExportPreferences(updatedPreferences)

    const blob = await bookletsApi.exportDocument(props.bookletId, {
      format: payload.format,
      include_table_of_contents: payload.includeTableOfContents,
      lesson_fields: normalizedFields,
      lang: locale.value,
    })
    const safeTitle = slugifyFilenamePart(detail.value.title)
    triggerBookletDownload(blob, `${safeTitle}.${payload.format}`)
    showBookletExportModal.value = false
  } catch {
    toast.error(t('lessons.exportFailed'))
  } finally {
    isSubmittingBookletExport.value = false
  }
}

const loadPrompts = (
  section: { prompts?: NamedPrompt[]; prompt?: string } | undefined,
  availableRef: typeof availableSummaryPrompts,
  selectedRef: typeof selectedSummaryPrompt,
) => {
  let prompts = section?.prompts ?? []
  if (prompts.length === 0 && section?.prompt) {
    prompts = [{ name: 'Default', text: section.prompt }]
  }
  availableRef.value = prompts
  if (prompts.length > 0 && !selectedRef.value) {
    selectedRef.value = prompts[0].name
  }
}

const openProcessModal = async () => {
  selectedProcesses.value = {
    transcribe: false,
    correct: false,
    edition: false,
    extraction: false,
    sources: false,
    summary: false,
    ideas: false,
    brief: false,
  }
  useFlexMode.value = true
  showProcessModal.value = true
  try {
    const config = await configApi.get()
    loadPrompts((config as AppConfig).transcribe, availableTranscribePrompts, selectedTranscribePrompt)
    loadPrompts((config as AppConfig).summary, availableSummaryPrompts, selectedSummaryPrompt)
    loadPrompts((config as AppConfig).ideas, availableIdeasPrompts, selectedIdeasPrompt)
    loadPrompts((config as AppConfig).correction, availableCorrectionPrompts, selectedCorrectionPrompt)
    loadPrompts((config as AppConfig).edition, availableEditionPrompts, selectedEditionPrompt)
    loadPrompts((config as AppConfig).extraction, availableExtractionPrompts, selectedExtractionPrompt)
    loadPrompts((config as AppConfig).sources, availableSourcesPrompts, selectedSourcesPrompt)
  } catch {
    // Keep modal usable even if prompt config cannot be loaded.
  }
}

const closeProcessModal = () => {
  if (isLaunchingTasks.value) return
  showProcessModal.value = false
}

const selectAllProcesses = () => {
  selectedProcesses.value = {
    transcribe: false,
    correct: true,
    edition: true,
    extraction: true,
    sources: true,
    summary: true,
    ideas: true,
    brief: true,
  }
}

const launchBookletTasks = async () => {
  if (!props.bookletId || !detail.value) return
  const selected = Object.entries(selectedProcesses.value)
    .filter(([, enabled]) => enabled)
    .map(([key]) => key)
  if (selected.length === 0) {
    toast.error(t('lessons.selectAtLeastOneProcess'))
    return
  }

  const taskTypeMap: Record<string, string> = {
    transcribe: 'transcription',
    correct: 'correction',
    edition: 'edition',
    extraction: 'extraction',
    sources: 'sources',
    summary: 'summary',
    ideas: 'ideas',
    brief: 'brief',
  }
  const taskParametersByType: Record<string, Record<string, unknown>> = {}
  if (selected.includes('transcribe')) {
    taskParametersByType.transcription = {
      max_concurrency: 10,
      prompt_type: selectedTranscribePrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('correct')) {
    taskParametersByType.correction = {
      segments_per_group: 100,
      max_concurrency: 10,
      prompt_type: selectedCorrectionPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('edition')) {
    taskParametersByType.edition = {
      words_per_group: 1000,
      max_concurrency: 10,
      prompt_type: selectedEditionPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('extraction')) {
    taskParametersByType.extraction = {
      max_concurrency: 10,
      prompt_type: selectedExtractionPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('sources')) {
    taskParametersByType.sources = {
      prompt_type: selectedSourcesPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('summary')) {
    taskParametersByType.summary = {
      prompt_type: selectedSummaryPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('ideas')) {
    taskParametersByType.ideas = {
      prompt_type: selectedIdeasPrompt.value,
      use_flex: useFlexMode.value,
    }
  }
  if (selected.includes('brief')) {
    taskParametersByType.brief = {
      use_flex: useFlexMode.value,
    }
  }

  try {
    isLaunchingTasks.value = true
    const response = await bookletsApi.launchTasks(props.bookletId, {
      task_types: selected.map((key) => taskTypeMap[key]).filter(Boolean),
      task_parameters_by_type: taskParametersByType,
      only_included_lessons: true,
    })
    toast.success(t('lessons.tasksCreated', { count: response.created_count }))
    showProcessModal.value = false
  } catch (e: any) {
    const detailMessage =
      e?.response?.data?.detail?.message ||
      e?.response?.data?.detail ||
      t('lessons.tasksCreationFailed')
    toast.error(String(detailMessage))
  } finally {
    isLaunchingTasks.value = false
  }
}

const formatDate = (dateString: string | null | undefined): string => {
  if (!dateString) return ''
  const date = new Date(dateString)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const formatDuration = (seconds: number | null | undefined): string => {
  if (!seconds) return ''
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const secs = Math.floor(seconds % 60)
  if (hours > 0) return `${hours}h ${minutes}m`
  if (minutes > 0) return `${minutes}m ${secs}s`
  return `${secs}s`
}

const saveChapter = async () => {
  if (!props.bookletId) return
  if (!chapterForm.value.chapter_title.trim()) return
  try {
    mutating.value = true
    const payload = {
      chapter_title: chapterForm.value.chapter_title.trim(),
      chapter_subtitle: chapterForm.value.chapter_subtitle.trim() || null,
      chapter_body: chapterForm.value.chapter_body.trim() || null,
      chapter_starts_new_page: chapterForm.value.chapter_starts_new_page,
    }
    if (editingChapterItemId.value != null) {
      await bookletsApi.updateChapter(props.bookletId, editingChapterItemId.value, payload)
    } else {
      await bookletsApi.addChapter(props.bookletId, payload)
    }
    await loadDetail()
    showAddChapterModal.value = false
    editingChapterItemId.value = null
  } finally {
    mutating.value = false
  }
}

const moveItem = async (itemId: number, direction: 'up' | 'down') => {
  if (!props.bookletId || !detail.value) return
  const ids = orderedItems.value.map((i) => i.id)
  const idx = ids.findIndex((id) => id === itemId)
  if (idx < 0) return
  if (direction === 'up' && idx === 0) return
  if (direction === 'down' && idx === ids.length - 1) return
  const swapWith = direction === 'up' ? idx - 1 : idx + 1
  ;[ids[idx], ids[swapWith]] = [ids[swapWith], ids[idx]]
  try {
    mutating.value = true
    await bookletsApi.reorderItems(props.bookletId, ids)
    await loadDetail()
  } finally {
    mutating.value = false
  }
}

const removeItem = async (item: BookletItem) => {
  if (!props.bookletId) return
  const confirmMessage =
    item.item_type === 'chapter' ? t('booklets.removeChapterConfirm') : t('booklets.removeLessonConfirm')
  if (!window.confirm(confirmMessage)) return
  try {
    mutating.value = true
    await bookletsApi.removeItem(props.bookletId, item.id)
    await loadDetail()
  } finally {
    mutating.value = false
  }
}

const openLessonFromItem = (item: BookletItem) => {
  if (item.item_type !== 'lesson' || item.lesson_id == null) return
  const lesson = allLessons.value.find((l) => l.id === item.lesson_id)
  if (!lesson?.hashid) return
  window.location.href = `/lessons/${lesson.hashid}`
}

const onDragStart = (itemId: number) => {
  draggingItemId.value = itemId
  dragOverItemId.value = itemId
}

const onDragOver = (itemId: number, event: DragEvent) => {
  event.preventDefault()
  dragOverItemId.value = itemId
}

const onDragEnd = () => {
  draggingItemId.value = null
  dragOverItemId.value = null
}

const onDrop = async (targetItemId: number) => {
  if (!props.bookletId || !detail.value) return
  const sourceItemId = draggingItemId.value
  onDragEnd()
  if (!sourceItemId || sourceItemId === targetItemId) return

  const ids = orderedItems.value.map((i) => i.id)
  const sourceIdx = ids.findIndex((id) => id === sourceItemId)
  const targetIdx = ids.findIndex((id) => id === targetItemId)
  if (sourceIdx < 0 || targetIdx < 0) return

  const [moved] = ids.splice(sourceIdx, 1)
  ids.splice(targetIdx, 0, moved)
  try {
    mutating.value = true
    await bookletsApi.reorderItems(props.bookletId, ids)
    await loadDetail()
  } finally {
    mutating.value = false
  }
}

onMounted(async () => {
  try {
    loadingPicker.value = true
    await Promise.all([loadDetail(), loadLessons(), loadCourseTree()])
  } finally {
    loadingPicker.value = false
  }
})
watch(() => props.bookletId, () => {
  selectedTab.value = 0
  void loadDetail()
})
</script>

<template>
  <div class="space-y-4">
    <button
      class="text-sm text-indigo-600 dark:text-indigo-400 hover:underline"
      @click="emit('back')"
    >
      {{ t('booklets.backToList') }}
    </button>

    <div v-if="loading" class="p-8 text-center text-gray-500 dark:text-gray-400">
      {{ t('booklets.loadingDetail') }}
    </div>

    <div
      v-else-if="detail"
      class="bg-white dark:bg-gray-800 shadow-sm rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden"
    >
      <div class="px-5 py-4 border-b border-gray-200 dark:border-gray-700">
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <h3 class="text-lg font-semibold text-gray-900 dark:text-white">
              {{ detail.title }}
            </h3>
            <p v-if="detail.subtitle" class="text-sm text-gray-500 dark:text-gray-400 mt-1">
              {{ detail.subtitle }}
            </p>
          </div>
          <div class="flex flex-col items-end gap-2">
            <div class="flex flex-wrap justify-end gap-2">
              <button
                class="flex-shrink-0 inline-flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-md transition-colors text-white bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
                :disabled="mutating || isLaunchingTasks || orderedItems.length === 0"
                @click="openProcessModal"
              >
                <CogIcon class="h-4 w-4" />
                {{ t('lessons.processLesson') }}
              </button>
              <button
                class="flex-shrink-0 inline-flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-md transition-colors text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
                :disabled="mutating || !canOpenEditBookletModal"
                @click="openEditBookletModal"
              >
                <PencilIcon class="h-4 w-4" />
                {{ t('booklets.actions.edit') }}
              </button>
              <button
                class="inline-flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-md transition-colors text-white bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
                :disabled="mutating || isSubmittingBookletExport"
                @click="openBookletExportModal"
              >
                <ArrowDownTrayIcon class="h-4 w-4" />
                {{ isSubmittingBookletExport ? t('lessons.exporting') : t('lessons.exportAction') }}
              </button>
              <button
                class="flex-shrink-0 inline-flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-md transition-colors text-red-700 dark:text-red-400 bg-red-50 dark:bg-red-900/20 hover:bg-red-100 dark:hover:bg-red-900/30 disabled:opacity-50 disabled:cursor-not-allowed"
                :disabled="mutating || isSubmittingBookletExport"
                @click="deleteBooklet"
              >
                <TrashIcon class="h-4 w-4" />
                {{ t('booklets.actions.delete') }}
              </button>
            </div>
          </div>
        </div>
        <p v-if="detail.description" class="text-sm text-gray-600 dark:text-gray-300 mt-3">
          {{ detail.description }}
        </p>
        <div class="mt-3">
          <span :class="['inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium', statusClass(detail.status)]">
            {{ t(`booklets.status.${detail.status}`) }}
          </span>
        </div>
      </div>

      <TabGroup v-if="hasSynthesis" as="div" :selected-index="selectedTab" @change="selectedTab = $event">
        <TabList class="flex gap-6 border-b border-gray-200 px-5 dark:border-gray-700">
          <Tab v-for="tab in BOOKLET_TABS" :key="tab" v-slot="{ selected }" class="focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500">
            <span
              :class="[
                '-mb-px block border-b-2 py-3 text-sm font-medium',
                selected
                  ? 'border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400'
                  : 'border-transparent text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white',
              ]"
            >
              {{ t(`booklets.tabs.${tab}`) }}
            </span>
          </Tab>
        </TabList>
      </TabGroup>

      <div v-if="activeTab === 'synthesis'" class="p-5">
        <SynthesisPanel :booklet-id="detail.id" :editable="isDraft" />
      </div>
      <div v-else class="p-5">
        <div class="mb-3 flex items-center justify-between gap-3">
          <h4 class="text-sm font-semibold text-gray-900 dark:text-white">
            {{ t('booklets.itemsTitle') }}
          </h4>
          <div class="flex justify-end gap-2">
            <button
              class="inline-flex items-center gap-2 px-4 py-2 text-sm rounded-md bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200 hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="mutating || isExportingItemsCsv || isImportingItemsCsv || orderedItems.length === 0"
              @click="exportItemsCsv"
            >
              <ArrowDownTrayIcon class="h-4 w-4" />
              {{ isExportingItemsCsv ? t('lessons.exporting') : t('booklets.actions.exportItemsCsv') }}
            </button>
            <button
              class="inline-flex items-center gap-2 px-4 py-2 text-sm rounded-md bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200 hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="!isDraft || mutating || isImportingItemsCsv || isExportingItemsCsv"
              @click="openItemsCsvImportPicker"
            >
              <ArrowUpTrayIcon class="h-4 w-4" />
              {{ isImportingItemsCsv ? t('booklets.actions.importingItemsCsv') : t('booklets.actions.importItemsCsv') }}
            </button>
            <button
              class="inline-flex items-center gap-2 px-4 py-2 text-sm rounded-md bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="!isDraft || mutating || loadingPicker"
              @click="openAddModal"
            >
              <PlusIcon class="h-4 w-4" />
              {{ t('booklets.actions.addLesson') }}
            </button>
            <button
              class="inline-flex items-center gap-2 px-4 py-2 text-sm rounded-md bg-purple-600 text-white hover:bg-purple-500 disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="!isDraft || mutating"
              @click="openAddChapterModal"
            >
              <PlusIcon class="h-4 w-4" />
              {{ t('booklets.actions.addChapter') }}
            </button>
          </div>
        </div>
        <p v-if="!isDraft" class="mb-3 text-xs text-amber-600 dark:text-amber-400 text-right">
          {{ t('booklets.compositionLocked') }}
        </p>
        <input
          ref="itemsCsvInput"
          type="file"
          accept=".csv,text/csv"
          class="hidden"
          @change="handleItemsCsvImport"
        />
        <p v-if="isDraft" class="text-xs text-gray-500 dark:text-gray-400 mb-2">
          {{ t('booklets.dragHint') }}
        </p>
        <div v-if="orderedItems.length === 0" class="text-sm text-gray-500 dark:text-gray-400">
          {{ t('booklets.noItems') }}
        </div>
        <div v-else class="space-y-2">
          <div
            v-for="(row, idx) in orderedItems"
            :key="row.id"
            :draggable="isDraft && !mutating"
            class="flex items-center gap-3 rounded-md border border-gray-200 dark:border-gray-700 px-3 py-2"
            :class="{
              'cursor-grab': isDraft && !mutating,
              'opacity-70': draggingItemId === row.id,
              'ring-2 ring-indigo-300 dark:ring-indigo-700': dragOverItemId === row.id && draggingItemId !== row.id,
            }"
            @dragstart="onDragStart(row.id)"
            @dragover="onDragOver(row.id, $event)"
            @drop.prevent="onDrop(row.id)"
            @dragend="onDragEnd"
          >
            <span class="text-xs text-gray-500 dark:text-gray-400 w-7">{{ row.position }}.</span>
            <div class="flex-1 min-w-0">
              <span class="block text-sm text-gray-900 dark:text-gray-100 truncate">
                {{
                  row.item_type === 'chapter'
                    ? row.chapter_title || t('booklets.untitledChapter')
                    : row.custom_title || row.lesson_title || `Lesson #${row.lesson_id}`
                }}
              </span>
              <span
                v-if="getItemLessonMetadataText(row)"
                class="block text-xs text-gray-500 dark:text-gray-400 truncate mt-0.5"
              >
                {{ getItemLessonMetadataText(row) }}
              </span>
            </div>
            <span
              v-if="row.item_type === 'lesson' && row.lesson_status"
              class="text-xs text-gray-500 dark:text-gray-400"
            >
              {{ row.lesson_status }}
            </span>
            <span
              v-if="row.item_type === 'chapter'"
              class="text-xs rounded px-2 py-0.5 bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300"
            >
              {{ t('booklets.chapterBadge') }}
            </span>
            <div class="flex items-center gap-1 ml-2">
              <button
                v-if="row.item_type === 'lesson' && row.lesson_id != null"
                class="p-1.5 text-xs rounded border border-indigo-300 dark:border-indigo-700 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 disabled:opacity-50"
                :title="t('booklets.actions.openLesson')"
                :disabled="mutating"
                @click="openLessonFromItem(row)"
              >
                <ArrowTopRightOnSquareIcon class="h-4 w-4" />
              </button>
              <button
                v-if="row.item_type === 'chapter'"
                class="px-2 py-1 text-xs rounded border border-purple-300 dark:border-purple-700 text-purple-700 dark:text-purple-300 hover:bg-purple-50 dark:hover:bg-purple-900/20 disabled:opacity-50"
                :disabled="mutating"
                @click="openEditChapterModal(row)"
              >
                {{ t('booklets.actions.viewEditChapter') }}
              </button>
              <button
                class="px-2 py-1 text-xs rounded border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700 disabled:opacity-50"
                :disabled="!isDraft || mutating || idx === 0"
                @click="moveItem(row.id, 'up')"
              >
                ↑
              </button>
              <button
                class="px-2 py-1 text-xs rounded border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700 disabled:opacity-50"
                :disabled="!isDraft || mutating || idx === orderedItems.length - 1"
                @click="moveItem(row.id, 'down')"
              >
                ↓
              </button>
              <button
                class="px-2 py-1 text-xs rounded border border-red-300 dark:border-red-700 text-red-700 dark:text-red-300 hover:bg-red-50 dark:hover:bg-red-900/20 disabled:opacity-50"
                :disabled="!isDraft || mutating"
                @click="removeItem(row)"
              >
                {{ row.item_type === 'chapter' ? t('booklets.actions.removeChapter') : t('booklets.actions.removeLesson') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div
      v-if="showProcessModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      @click.self="closeProcessModal"
    >
      <div class="w-[min(96vw,1100px)] bg-white dark:bg-gray-800 rounded-lg shadow-xl border border-gray-200 dark:border-gray-700">
        <div class="p-5 md:p-6 max-h-[85vh] overflow-y-auto">
          <div class="flex items-start justify-between gap-4 mb-6">
            <div class="flex items-center gap-4 min-w-0">
              <div class="flex-shrink-0 w-12 h-12 rounded-full bg-indigo-100 dark:bg-indigo-900/30 flex items-center justify-center">
                <CogIcon class="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
              </div>
              <div>
                <h3 class="text-lg font-semibold text-gray-900 dark:text-white">
                  {{ t('lessons.processLessonTitle') }}
                </h3>
                <p class="text-sm text-gray-600 dark:text-gray-400 mt-1">
                  {{ t('lessons.processLessonDescription') }}
                </p>
              </div>
            </div>
            <div class="flex flex-col sm:flex-row items-end sm:items-center gap-2 flex-shrink-0">
              <label class="inline-flex items-center gap-2 px-3 py-1.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-900/20 border border-indigo-200 dark:border-indigo-800 rounded-md cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="useFlexMode"
                  class="w-3.5 h-3.5 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                {{ t('lessons.useFlexMode') }}
              </label>
              <button
                @click="selectAllProcesses"
                class="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-900/20 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 rounded-md transition-colors"
              >
                <CheckCircleIcon class="h-3.5 w-3.5" />
                {{ t('lessons.selectAllRemaining') }}
              </button>
            </div>
          </div>

          <div class="space-y-2 mb-6">
            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.transcribe"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processTranscribe') }}
                  </div>
                  <div v-if="!selectedProcesses.transcribe" class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processTranscribeDesc') }}
                  </div>
                  <p
                    v-else
                    class="flex items-start gap-1 text-xs font-medium text-amber-700 dark:text-amber-300"
                  >
                    <ExclamationTriangleIcon class="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
                    <span>{{ t('booklets.replaceTranscriptsWarning') }}</span>
                  </p>
                </div>
              </label>
              <div v-if="selectedProcesses.transcribe && availableTranscribePrompts.length > 0">
                <label for="booklet-transcribe-prompt" class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.transcriptionPromptType') }}
                </label>
                <select
                  id="booklet-transcribe-prompt"
                  v-model="selectedTranscribePrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableTranscribePrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.correct"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processCorrect') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processCorrectDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.correct && availableCorrectionPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.correctionPromptType') }}
                </label>
                <select
                  v-model="selectedCorrectionPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableCorrectionPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.edition"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processEdition') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processEditionDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.edition && availableEditionPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.editionPromptType') }}
                </label>
                <select
                  v-model="selectedEditionPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableEditionPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.extraction"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processExtraction') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processExtractionDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.extraction && availableExtractionPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.extractionPromptType') }}
                </label>
                <select
                  v-model="selectedExtractionPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableExtractionPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.sources"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processSources') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processSourcesDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.sources && availableSourcesPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.sourcesPromptType') }}
                </label>
                <select
                  v-model="selectedSourcesPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableSourcesPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.summary"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processSummary') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processSummaryDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.summary && availableSummaryPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.summaryPromptType') }}
                </label>
                <select
                  v-model="selectedSummaryPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableSummaryPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.ideas"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processIdeas') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processIdeasDesc') }}
                  </div>
                </div>
              </label>
              <div v-if="selectedProcesses.ideas && availableIdeasPrompts.length > 0">
                <label class="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {{ t('lessons.ideasPromptType') }}
                </label>
                <select
                  v-model="selectedIdeasPrompt"
                  class="w-full px-3 py-2 text-sm border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:ring-2 focus:ring-indigo-500"
                >
                  <option v-for="prompt in availableIdeasPrompts" :key="prompt.name" :value="prompt.name">
                    {{ prompt.name }}
                  </option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(16rem,20rem)] gap-3 items-start">
              <label class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer transition-colors">
                <input
                  type="checkbox"
                  v-model="selectedProcesses.brief"
                  class="w-4 h-4 text-indigo-600 border-gray-300 rounded focus:ring-indigo-500"
                />
                <div class="flex-1">
                  <div class="text-sm font-medium text-gray-900 dark:text-white">
                    {{ t('lessons.processBrief') }}
                  </div>
                  <div class="text-xs text-gray-500 dark:text-gray-400">
                    {{ t('lessons.processBriefDesc') }}
                  </div>
                </div>
              </label>
            </div>
          </div>

          <div class="flex justify-end gap-3">
            <button
              @click="closeProcessModal"
              :disabled="isLaunchingTasks"
              class="px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 hover:bg-gray-50 dark:hover:bg-gray-600 rounded-md transition-colors disabled:opacity-50"
            >
              {{ t('lessons.cancel') }}
            </button>
            <button
              @click="launchBookletTasks"
              :disabled="isLaunchingTasks"
              class="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 disabled:bg-indigo-400 rounded-md transition-colors"
            >
              <CogIcon class="h-4 w-4" />
              {{ isLaunchingTasks ? t('lessons.creating') : t('lessons.createTasks') }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div
      v-if="showEditBookletModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      @click.self="closeEditBookletModal"
    >
      <div class="w-full max-w-lg bg-white dark:bg-gray-800 rounded-lg shadow-xl border border-gray-200 dark:border-gray-700">
        <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <h3 class="text-lg font-semibold text-gray-900 dark:text-white">
            {{ t('booklets.editTitle') }}
          </h3>
        </div>
        <form class="px-6 py-4 space-y-4" @submit.prevent="saveBookletMeta">
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.fields.title') }}
            </label>
            <input
              v-model="bookletForm.title"
              type="text"
              :disabled="!canEditBookletMetadata"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.placeholders.title')"
            />
          </div>
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.fields.subtitle') }}
            </label>
            <input
              v-model="bookletForm.subtitle"
              type="text"
              :disabled="!canEditBookletMetadata"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.placeholders.subtitle')"
            />
          </div>
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.fields.description') }}
            </label>
            <textarea
              v-model="bookletForm.description"
              rows="3"
              :disabled="!canEditBookletMetadata"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.placeholders.description')"
            />
          </div>
          <div>
            <label for="booklet-type" class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.type.label') }}
            </label>
            <select
              id="booklet-type"
              v-model="bookletForm.booklet_type"
              :disabled="!canEditBookletMetadata"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-2 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="collection">{{ t('booklets.type.collection') }}</option>
              <option value="synthesis">{{ t('booklets.type.synthesis') }}</option>
            </select>
            <p class="mt-1 text-xs text-gray-500 dark:text-gray-400">{{ t('booklets.type.hint') }}</p>
          </div>
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.templateFields.status') }}
            </label>
            <select
              v-model="bookletForm.status"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
            >
              <option
                v-for="statusOption in bookletStatusOptions"
                :key="statusOption"
                :value="statusOption"
                :disabled="statusOption === 'ready' && !canSetReady"
              >
                {{ t(`booklets.status.${statusOption}`) }}
              </option>
            </select>
            <p v-if="!canSetReady" class="mt-1 text-xs text-amber-700 dark:text-amber-400">
              {{ t('booklets.validation.readyRequiresValidatedLessons') }}
            </p>
          </div>
          <div class="flex justify-end gap-2 pt-2">
            <button
              type="button"
              class="px-4 py-2 text-sm rounded-md border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
              @click="closeEditBookletModal"
            >
              {{ t('booklets.actions.cancel') }}
            </button>
            <button
              type="submit"
              :disabled="mutating || !bookletForm.title.trim()"
              class="px-4 py-2 text-sm rounded-md bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {{ mutating ? t('booklets.actions.saving') : t('booklets.actions.save') }}
            </button>
          </div>
        </form>
      </div>
    </div>

    <BookletDocumentModal
      :is-open="showBookletExportModal"
      :submitting="isSubmittingBookletExport"
      :default-format="bookletExportPreferences.format"
      :default-fields="bookletExportPreferences.includeFields"
      :default-include-table-of-contents="bookletExportPreferences.includeTableOfContents"
      @close="closeBookletExportModal"
      @export="handleBookletExport"
    />

    <div
      v-if="showAddModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      @click.self="closeAddModal"
    >
      <div class="w-full max-w-6xl max-h-[90vh] bg-white dark:bg-gray-800 rounded-lg shadow-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
        <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
          <h3 class="text-lg font-semibold text-gray-900 dark:text-white">
            {{ t('booklets.addLessonModalTitle') }}
          </h3>
          <button
            class="px-3 py-1.5 text-sm rounded-md border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
            @click="closeAddModal"
          >
            {{ t('lessons.close') }}
          </button>
        </div>

        <div class="p-5 grid grid-cols-1 lg:grid-cols-3 gap-4 max-h-[calc(90vh-4.5rem)] overflow-hidden">
          <!-- Left panel: course tree -->
          <aside class="lg:col-span-1 bg-white dark:bg-gray-800 shadow-sm rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden">
            <div class="px-4 py-3 border-b border-gray-200 dark:border-gray-700">
              <h4 class="text-sm font-semibold text-gray-900 dark:text-white">
                {{ t('courses.title') }}
              </h4>
            </div>

            <div v-if="loadingPicker" class="p-4 text-center text-sm text-gray-400 dark:text-gray-500">
              {{ t('booklets.loadingPicker') }}
            </div>

            <div v-else class="overflow-y-auto" style="max-height: calc(90vh - 14rem)">
              <button
                @click="selectedCourseNode = null"
                :class="[
                  'w-full flex items-center gap-2 px-4 py-2 text-sm transition-colors',
                  !selectedCourseNode
                    ? 'bg-indigo-50 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400 font-semibold'
                    : 'text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50',
                ]"
              >
                <DocumentTextIcon class="h-5 w-5 flex-shrink-0" />
                <span class="flex-1 text-left truncate">{{ t('booklets.allAvailableLessons') }}</span>
              </button>

              <CourseTreeItem
                v-for="node in courseTree"
                :key="node.id"
                :node="node"
                :depth="0"
                :expanded="expandedCourses"
                :selected-id="selectedCourseNode?.id ?? null"
                :show-actions="false"
                @toggle="toggleCourse"
                @select="selectCourseNode"
              />
            </div>
          </aside>

          <!-- Right panel: available lessons -->
          <div class="lg:col-span-2 min-w-0">
            <div v-if="modalLessons.length === 0" class="bg-white dark:bg-gray-800 shadow-sm rounded-lg p-8 text-center text-gray-500 dark:text-gray-400 border border-gray-200 dark:border-gray-700">
              {{ t('booklets.noAvailableLessons') }}
            </div>

            <div v-else class="space-y-3">
              <div class="flex justify-end">
                <button
                  class="inline-flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-md bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
                  :disabled="!isDraft || mutating || modalAvailableLessons.length === 0"
                  @click="addModalAvailableLessons"
                >
                  <PlusIcon class="h-4 w-4" />
                  {{ t('booklets.actions.addAllSelected', { count: modalAvailableLessons.length }) }}
                </button>
              </div>

              <div class="grid grid-cols-1 md:grid-cols-2 gap-3 overflow-y-auto" style="max-height: calc(90vh - 17.5rem)">
                <button
                  v-for="lesson in modalLessons"
                  :key="lesson.id"
                  class="text-left bg-white dark:bg-gray-800 shadow-sm rounded-lg p-4 transition-all border border-gray-200 dark:border-gray-700 disabled:cursor-not-allowed"
                  :class="{
                    'hover:shadow-md dark:hover:shadow-gray-900/50': !selectedLessonIds.has(lesson.id) && isDraft && !mutating,
                    'opacity-60 bg-gray-50 dark:bg-gray-900/30': selectedLessonIds.has(lesson.id),
                  }"
                  :disabled="!isDraft || mutating || selectedLessonIds.has(lesson.id)"
                  @click="addLesson(lesson.id)"
                >
                  <div class="flex items-start justify-between gap-2 mb-2">
                    <div class="flex items-start gap-2 min-w-0">
                      <DocumentTextIcon class="h-5 w-5 text-indigo-600 dark:text-indigo-400 flex-shrink-0 mt-0.5" />
                      <h5 class="text-sm font-semibold text-gray-900 dark:text-white line-clamp-2">
                        {{ lesson.title }}
                      </h5>
                    </div>
                    <span
                      v-if="selectedLessonIds.has(lesson.id)"
                      class="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300"
                    >
                      {{ t('booklets.alreadySelected') }}
                    </span>
                  </div>
                  <p class="text-xs text-gray-500 dark:text-gray-400 mb-2">
                    {{ lesson.course?.name || t('booklets.uncategorizedLessons') }}
                  </p>
                  <div class="flex items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
                    <ClockIcon class="h-3.5 w-3.5" />
                    <span>{{ formatDate(lesson.date) }}</span>
                    <span v-if="lesson.duration" class="text-gray-400 dark:text-gray-500">·</span>
                    <span v-if="lesson.duration">{{ formatDuration(lesson.duration) }}</span>
                  </div>
                  <p v-if="lesson.brief" class="text-xs text-gray-600 dark:text-gray-400 mt-2 line-clamp-2">
                    {{ lesson.brief }}
                  </p>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div
      v-if="showAddChapterModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      @click.self="closeAddChapterModal"
    >
      <div class="w-full max-w-xl bg-white dark:bg-gray-800 rounded-lg shadow-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
        <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
          <h3 class="text-lg font-semibold text-gray-900 dark:text-white">
            {{ chapterModalIsEditing ? t('booklets.editChapterModalTitle') : t('booklets.addChapterModalTitle') }}
          </h3>
          <button
            class="px-3 py-1.5 text-sm rounded-md border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
            @click="closeAddChapterModal"
          >
            {{ t('booklets.actions.cancel') }}
          </button>
        </div>
        <div class="p-5 space-y-4">
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.chapterFields.title') }}
            </label>
            <input
              v-model="chapterForm.chapter_title"
              type="text"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.chapterPlaceholders.title')"
              :disabled="mutating || chapterModalReadOnly"
            />
          </div>
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.chapterFields.subtitle') }}
            </label>
            <input
              v-model="chapterForm.chapter_subtitle"
              type="text"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.chapterPlaceholders.subtitle')"
              :disabled="mutating || chapterModalReadOnly"
            />
          </div>
          <div>
            <label class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {{ t('booklets.chapterFields.body') }}
            </label>
            <textarea
              v-model="chapterForm.chapter_body"
              rows="4"
              class="w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-gray-100"
              :placeholder="t('booklets.chapterPlaceholders.body')"
              :disabled="mutating || chapterModalReadOnly"
            />
          </div>
          <label class="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input
              v-model="chapterForm.chapter_starts_new_page"
              type="checkbox"
              class="rounded border-gray-300 dark:border-gray-600"
              :disabled="mutating || chapterModalReadOnly"
            />
            {{ t('booklets.chapterFields.startsNewPage') }}
          </label>
          <div class="flex justify-end">
            <button
              class="px-4 py-2 text-sm rounded-md bg-purple-600 text-white hover:bg-purple-500 disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="mutating || chapterModalReadOnly || !chapterForm.chapter_title.trim()"
              @click="saveChapter"
            >
              {{ chapterModalIsEditing ? t('booklets.actions.saveChapter') : t('booklets.actions.addChapter') }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
