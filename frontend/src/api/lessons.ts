import { apiClient } from './client'
import type {
  LessonListItem,
  LessonDetail,
  LessonHebrewTerm,
  LessonIdeas,
  HebrewDisplaySettings,
  LessonCreate,
  LessonUpdate,
  LessonStatus,
  AudioUrlResponse,
  LessonDocumentUrlResponse,
  ContentType,
  LessonVersion,
  VersionDiffResponse,
  AuditLogRow,
  LessonBulkCsvImportResponse,
  LessonWorkflowStep,
  LessonWorkflowStepStatus,
} from './types'

export const lessonsApi = {
  list: (params?: { course_id?: number; course_ids?: string }) =>
    apiClient.get<LessonListItem[]>('/lessons', { params }).then((r) => r.data),

  listDeleted: () =>
    apiClient.get<LessonListItem[]>('/lessons/deleted').then((r) => r.data),

  get: (hashid: string) =>
    apiClient.get<LessonDetail>(`/lessons/${hashid}`).then((r) => r.data),

  /** Glossary entries used in the lesson's Hebrew-mode texts (any lesson reader). */
  hebrewTerms: (hashid: string) =>
    apiClient.get<LessonHebrewTerm[]>(`/lessons/${hashid}/hebrew-terms`).then((r) => r.data),

  /** Current ideas of the lesson; null when they were never extracted. */
  ideas: (hashid: string) =>
    apiClient.get<LessonIdeas | null>(`/lessons/${hashid}/ideas`).then((r) => r.data),

  create: (data: LessonCreate) =>
    apiClient.post<LessonDetail>('/lessons', data).then((r) => r.data),

  update: (hashid: string, data: LessonUpdate) =>
    apiClient.patch<LessonDetail>(`/lessons/${hashid}`, data).then((r) => r.data),

  realignEdited: (hashid: string) =>
    apiClient.post<LessonDetail>(`/lessons/${hashid}/edited/realign`).then((r) => r.data),

  realignSummary: (hashid: string) =>
    apiClient.post<LessonDetail>(`/lessons/${hashid}/summary/realign`).then((r) => r.data),

  delete: (hashid: string) => apiClient.delete(`/lessons/${hashid}`),

  restore: (hashid: string) =>
    apiClient.post<LessonDetail>(`/lessons/${hashid}/restore`).then((r) => r.data),

  updateStatus: (hashid: string, status: LessonStatus) =>
    apiClient.patch<LessonDetail>(`/lessons/${hashid}/status`, { status }).then((r) => r.data),

  updateStepStatus: (hashid: string, step: LessonWorkflowStep, status: LessonWorkflowStepStatus) =>
    apiClient
      .patch<LessonDetail>(`/lessons/${hashid}/steps/${step}/status`, { status })
      .then((r) => r.data),

  listVersions: (
    hashid: string,
    params: { content_type: ContentType; limit?: number; before?: number },
  ) =>
    apiClient
      .get<LessonVersion[]>(`/lessons/${hashid}/versions`, { params })
      .then((r) => r.data),

  getVersion: (hashid: string, versionId: string) =>
    apiClient
      .get<LessonVersion>(`/lessons/${hashid}/versions/${versionId}`)
      .then((r) => r.data),

  getVersionDiff: (hashid: string, versionAId: string, versionBId: string) =>
    apiClient
      .get<VersionDiffResponse>(`/lessons/${hashid}/versions/${versionAId}/diff/${versionBId}`)
      .then((r) => r.data),

  restoreVersion: (hashid: string, versionId: string, reason: string) =>
    apiClient
      .post<LessonVersion>(`/lessons/${hashid}/versions/${versionId}/restore`, { reason })
      .then((r) => r.data),

  checkpointVersion: (hashid: string, contentType: ContentType, reason: string) =>
    apiClient
      .post<LessonVersion>(`/lessons/${hashid}/versions/checkpoint`, {
        content_type: contentType,
        reason,
      })
      .then((r) => r.data),

  getLessonAuditLog: (hashid: string, params?: { limit?: number; before_id?: number }) =>
    apiClient
      .get<AuditLogRow[]>(`/lessons/${hashid}/audit-log`, { params })
      .then((r) => r.data),

  getAudioUrl: (hashid: string) =>
    apiClient.get<AudioUrlResponse>(`/lessons/${hashid}/audio-url`).then((r) => r.data),

  getDocumentUrl: (hashid: string, documentIndex: number) =>
    apiClient
      .get<LessonDocumentUrlResponse>(`/lessons/${hashid}/documents/${documentIndex}/url`)
      .then((r) => r.data),

  uploadDocument: (hashid: string, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return apiClient
      .post<LessonDetail>(`/lessons/${hashid}/documents`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },

  deleteDocument: (hashid: string, documentIndex: number) =>
    apiClient
      .delete<LessonDetail>(`/lessons/${hashid}/documents/${documentIndex}`)
      .then((r) => r.data),

  exportDocument: (
    hashid: string,
    exportType: 'summary' | 'edited' | 'transcript' | 'sources' | 'sources_detailed',
    options: {
      format: 'md' | 'docx' | 'pdf'
      include_fields?: string[]
      transcript_type?: 'initial' | 'corrected'
      lang?: string
      /** Hebrew display of a Hebrew-mode text; omitted = exported as stored. */
      hebrew?: HebrewDisplaySettings
    },
  ) => {
    const query = new URLSearchParams()
    query.append('format', options.format)
    ;(options.include_fields ?? []).forEach((field) => query.append('include_fields', field))
    if (exportType === 'transcript' && options.transcript_type) {
      query.append('transcript_type', options.transcript_type)
    }
    if (options.lang) {
      query.append('lang', options.lang)
    }
    if (options.hebrew) {
      query.append('hebrew_primary', options.hebrew.primary)
      query.append('hebrew_supplement', options.hebrew.supplement)
      query.append('hebrew_frequency', options.hebrew.frequency)
      query.append('hebrew_quotations', String(options.hebrew.quotations_in_hebrew))
    }
    return apiClient
      .get<Blob>(`/lessons/${hashid}/exports/${exportType}?${query.toString()}`, {
        responseType: 'blob',
      })
      .then((r) => r.data)
  },

  importDocument: (
    hashid: string,
    importType: 'summary' | 'edited' | 'transcript',
    file: File,
  ) => {
    const formData = new FormData()
    formData.append('file', file)
    return apiClient
      .post<LessonDetail>(`/lessons/${hashid}/imports/${importType}`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },

  exportBulkCsv: () =>
    apiClient
      .get<Blob>('/lessons/bulk/csv/export', { responseType: 'blob' })
      .then((r) => r.data),

  importBulkCsv: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return apiClient
      .post<LessonBulkCsvImportResponse>('/lessons/bulk/csv/import', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },
}
