import { apiClient } from './client'
import type {
  BookletSynthesisOverview,
  PublishedSynthesis,
  PublishedSynthesisList,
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

  /** Finished syntheses, for every role. */
  listPublished: () => apiClient.get<PublishedSynthesisList>('/syntheses').then((r) => r.data),

  published: (bookletId: number) =>
    apiClient.get<PublishedSynthesis>(`/syntheses/${bookletId}`).then((r) => r.data),
}
