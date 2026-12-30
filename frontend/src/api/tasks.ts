import { apiClient } from './client'
import type { Task, TaskCreate, TaskPromptNames } from './types'

export const tasksApi = {
  list: () => apiClient.get<Task[]>('/tasks').then((r) => r.data),

  get: (id: number) => apiClient.get<Task>(`/tasks/${id}`).then((r) => r.data),

  // For the launch dialogs: editors cannot read the configuration.
  promptNames: () => apiClient.get<TaskPromptNames>('/tasks/prompts').then((r) => r.data),

  create: (data: TaskCreate) =>
    apiClient.post<Task>('/tasks', data).then((r) => r.data),

  delete: (id: number) => apiClient.delete(`/tasks/${id}`),
}
