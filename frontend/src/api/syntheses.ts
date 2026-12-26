import { apiClient } from './client'
import type {
  BookletSynthesisOverview,
  PublishedSynthesis,
  PublishedSynthesisList,
  SynthesisExportOptions,
  SynthesisGroupRequest,
  SynthesisParagraph,
  SynthesisPlanRequest,
  SynthesisPlanUpdate,
  SynthesisSectionTextUpdate,
  SynthesisVersion,
  SynthesisWriteRequest,
  Task,
} from './types'

const base = (bookletId: number) => `/booklets/${bookletId}/synthesis`

const exportFile = (url: string, { format, hebrew, ...options }: SynthesisExportOptions) =>
  apiClient
    .get<Blob>(`${url}/exports/${format}`, {
      responseType: 'blob',
      params: {
        ...options,
        ...(hebrew && {
          hebrew_primary: hebrew.primary,
          hebrew_supplement: hebrew.supplement,
          hebrew_frequency: hebrew.frequency,
          hebrew_quotations: hebrew.quotations_in_hebrew,
        }),
      },
    })
    .then((r) => r.data)

export const synthesesApi = {
  overview: (bookletId: number) =>
    apiClient.get<BookletSynthesisOverview>(base(bookletId)).then((r) => r.data),

  version: (bookletId: number, versionId: number) =>
    apiClient.get<SynthesisVersion>(`${base(bookletId)}/versions/${versionId}`).then((r) => r.data),

  launchGrouping: (bookletId: number, data: SynthesisGroupRequest) =>
    apiClient.post<Task>(`${base(bookletId)}/group`, data).then((r) => r.data),

  launchPlan: (bookletId: number, versionId: number, data: SynthesisPlanRequest) =>
    apiClient.post<Task>(`${base(bookletId)}/versions/${versionId}/plan`, data).then((r) => r.data),

  updatePlan: (bookletId: number, versionId: number, data: SynthesisPlanUpdate) =>
    apiClient.put<SynthesisVersion>(`${base(bookletId)}/versions/${versionId}/plan`, data).then((r) => r.data),

  makeCurrent: (bookletId: number, versionId: number) =>
    apiClient.post(`${base(bookletId)}/versions/${versionId}/current`),

  launchWriting: (bookletId: number, versionId: number, data: SynthesisWriteRequest) =>
    apiClient.post<Task>(`${base(bookletId)}/versions/${versionId}/write`, data).then((r) => r.data),

  sectionParagraphs: (bookletId: number, versionId: number, sectionId: number) =>
    apiClient
      .get<SynthesisParagraph[]>(`${base(bookletId)}/versions/${versionId}/sections/${sectionId}/paragraphs`)
      .then((r) => r.data),

  updateSectionText: (
    bookletId: number,
    versionId: number,
    sectionId: number,
    data: SynthesisSectionTextUpdate,
  ) =>
    apiClient
      .put<SynthesisVersion>(`${base(bookletId)}/versions/${versionId}/sections/${sectionId}/text`, data)
      .then((r) => r.data),

  exportVersion: (bookletId: number, versionId: number, options: SynthesisExportOptions) =>
    exportFile(`${base(bookletId)}/versions/${versionId}`, options),

  exportPublished: (bookletId: number, options: SynthesisExportOptions) =>
    exportFile(`/syntheses/${bookletId}`, options),

  /** Finished syntheses, for every role. */
  listPublished: () => apiClient.get<PublishedSynthesisList>('/syntheses').then((r) => r.data),

  published: (bookletId: number) =>
    apiClient.get<PublishedSynthesis>(`/syntheses/${bookletId}`).then((r) => r.data),
}
