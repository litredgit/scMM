import { computed, ref, shallowRef, watch } from 'vue'
import type { Figure } from '../../../api/types'
import type { AnalysisPlotKind } from '../results'
import { useAnalysisContext } from './useAnalysisContext'

export function useStoredPlot(kind: () => AnalysisPlotKind | string) {
  const { store, info, refreshAnalysis } = useAnalysisContext()
  const figure = shallowRef<Figure>()
  const reloaded = ref(false)
  let generation = 0

  const identity = () =>
    JSON.stringify([
      store.current?.workspace_id,
      store.project?.path,
      store.project?.dataset?.id,
      info.value?.token[0],
      info.value?.token[1],
    ])

  watch(identity, () => {
    generation++
    figure.value = undefined
  })

  watch(
    () => info.value?.figures,
    (value) => {
      if (value && !value.includes(kind())) figure.value = undefined
    },
  )

  const metadata = computed(
    () =>
      (figure.value?.layout.meta ?? {}) as {
        notes?: string[]
        parameters?: Record<string, unknown>
      },
  )

  async function draw(
    options: Record<string, unknown> | (() => Record<string, unknown>),
    saved = false,
  ) {
    const target = identity()
    const token = ++generation
    const plotKind = kind()
    const payload = typeof options === 'function' ? options() : options
    await store.analysisTransaction(async (api) => {
      const value = saved
        ? await api.read<Figure>(`/analysis/figures/${plotKind}`)
        : await api.command<Figure>('/analysis/plot', { kind: plotKind, options: payload })
      if (value && target === identity() && token === generation && api.isCurrent?.() !== false) {
        figure.value = value
        reloaded.value = saved
        await refreshAnalysis(api)
      }
    })
  }

  return { store, info, figure, reloaded, metadata, draw }
}
