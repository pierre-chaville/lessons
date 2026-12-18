import { apiClient } from './client'
import type { Speaker, SpeakerCreate, SpeakerUpdate } from './types'

export const speakersApi = {
  /** All speakers in display order. */
  list: () => apiClient.get<Speaker[]>('/speakers').then((r) => r.data),

  create: (data: SpeakerCreate) => apiClient.post<Speaker>('/speakers', data).then((r) => r.data),

  update: (id: number, data: SpeakerUpdate) =>
    apiClient.patch<Speaker>(`/speakers/${id}`, data).then((r) => r.data),

  delete: (id: number) => apiClient.delete(`/speakers/${id}`),

  /** Move a speaker up or down; returns the full new order. */
  reorder: (id: number, direction: 'up' | 'down') =>
    apiClient.patch<Speaker[]>(`/speakers/${id}/reorder`, { direction }).then((r) => r.data),

  /** The stored voice sample (re-encoded MP3), for playback. */
  voiceSample: (id: number) =>
    apiClient
      .get<Blob>(`/speakers/${id}/voice-sample`, { responseType: 'blob' })
      .then((r) => r.data),

  /** Upload a voice sample (any audio file, 1–30 s); the backend re-encodes it. */
  uploadVoiceSample: (id: number, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return apiClient
      .put<Speaker>(`/speakers/${id}/voice-sample`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },

  deleteVoiceSample: (id: number) =>
    apiClient.delete<Speaker>(`/speakers/${id}/voice-sample`).then((r) => r.data),
}
