import { computed, ref, type ComputedRef, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { speakersApi } from '@/api/speakers'
import type { Speaker } from '@/api/types'

export interface SpeakerOption {
  value: number
  label: string
}

/**
 * Speakers for a lesson's speaker picker. Options keep the display order: the
 * first speaker is the default one, used when no speaker is picked (the
 * placeholder names it).
 */
export function useSpeakerOptions(): {
  speakers: Ref<Speaker[]>
  speakerOptions: ComputedRef<SpeakerOption[]>
  speakersPlaceholder: ComputedRef<string>
  fetchSpeakers: () => Promise<void>
} {
  const { t } = useI18n()
  const speakers = ref<Speaker[]>([])

  const speakerOptions = computed(() =>
    speakers.value.map((speaker) => ({ value: speaker.id, label: speaker.name })),
  )

  const speakersPlaceholder = computed(() =>
    speakers.value.length
      ? t('lessons.defaultSpeakerPlaceholder', { name: speakers.value[0].name })
      : t('lessons.noSpeakersDefined'),
  )

  async function fetchSpeakers() {
    try {
      speakers.value = await speakersApi.list()
    } catch {
      /* silent: the picker stays empty and the lesson uses the default speaker */
    }
  }

  return { speakers, speakerOptions, speakersPlaceholder, fetchSpeakers }
}
