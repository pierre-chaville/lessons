import { apiClient } from './client'
import type {
  BookletSynthesisOverview,
  SynthesisGroupRequest,
  SynthesisPlanRequest,
  SynthesisPlanUpdate,
  SynthesisVersion,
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
}
