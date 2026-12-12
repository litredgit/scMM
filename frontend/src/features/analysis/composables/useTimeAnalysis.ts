import { ref, computed, watch, shallowRef } from 'vue'
import { request } from '../../../api/client'
import { useReadScope } from '../../../api/readScope'
import { useViewState } from '../../../api/viewState'
import type { Figure, DataTable } from '../../../api/types'
import { useAnalysisContext } from './useAnalysisContext'

export type TimeResult = {
  key: string
  kind: string
  valid: boolean
  parameters: Record<string, unknown>
}
type TimeInfo = {
  results: TimeResult[]
  observations: string[]
  embeddings: string[]
  probability_keys: string[]
  feature_columns: string[]
  layers: string[]
  cells: string[]
  total_cells: number
  saved_plot_key?: string
}
export type TimeResultView = {
  key: string
  kind: string
  parameters: Record<string, unknown>
  tables: Record<string, DataTable>
}

export function useTimeAnalysis() {
  const { store, tab, timeAnalysis: form, refreshAnalysis, selectedFeatures } = useAnalysisContext()
  const info = ref<TimeInfo>()
  const result = shallowRef<TimeResultView>()
  const figure = shallowRef<Figure>()
  const search = ref('')
  const readError = ref('')
  let loadedVersion = ''
  const context = () =>
    JSON.stringify([store.current?.workspace_id, store.project?.path, store.project?.dataset?.id])
  const version = () => `${context()}|${store.project?.dataset?.revision}`
  const infoReads = useReadScope(
    () => [context(), store.project?.dataset?.revision, search.value],
    () => void load(),
  )
  const selected = computed(() =>
    info.value?.results.find((row) => row.key === form.selected_result),
  )
  const figureMeta = computed(
    () => (figure.value?.layout.meta ?? {}) as { notes?: string[]; time_result_key?: string },
  )
  async function load() {
    if (!store.current || !store.project?.dataset) return
    const target = version()
    const accept = infoReads.begin()
    if (!accept()) return
    try {
      const value = await request<TimeInfo>(
        `/workspace/analysis/time?query=${encodeURIComponent(search.value)}`,
        { workspace: store.current.workspace_id },
      )
      if (!accept()) return
      info.value = value
      loadedVersion = target
      readError.value = ''
      if (!value.results.some((row) => row.key === form.selected_result && row.valid)) {
        result.value = undefined
        figure.value = undefined
      }
    } catch (cause) {
      if (accept()) readError.value = cause instanceof Error ? cause.message : String(cause)
    }
  }
  watch(
    context,
    () => {
      loadedVersion = ''
      info.value = undefined
      result.value = undefined
      figure.value = undefined
      readError.value = ''
    },
    { immediate: true },
  )
  watch(
    () => store.project?.dataset?.revision,
    () => {
      figure.value = undefined
      result.value = undefined
    },
  )
  watch(
    [version, tab, () => store.busy],
    () => {
      if (tab.value === 'time' && !store.busy && loadedVersion !== version()) void load()
    },
    { immediate: true },
  )
  watch(
    () => form.selected_result,
    () => {
      result.value = undefined
      figure.value = undefined
      form.plot_branch = ''
      form.trend_feature = ''
    },
  )
  watch(
    () => form.time_kind,
    (kind) => {
      if (kind === 'acquisition_seconds') form.unit = 's'
      else if (kind === 'normalized_time' || kind === 'pseudotime') form.unit = 'unitless'
      else form.unit = ''
    },
  )
  function options() {
    if (form.mode === 'palantir')
      return {
        key: form.key,
        root_cell_id: form.root_cell_id,
        input_representation: form.input_representation,
        terminal_cell_ids:
          form.terminal_cell_ids === '' ? null : form.terminal_cell_ids.split('\n').filter(Boolean),
        layer: form.input_representation === 'X' ? form.layer : null,
        n_diff_components: form.n_diff_components,
        knn: form.knn,
        num_waypoints: form.num_waypoints,
        scale_components: form.scale_components,
        max_iterations: form.max_iterations,
        seed: form.seed,
        use_early_cell_as_start: form.use_early_cell_as_start,
      }
    if (form.mode === 'trend_clusters')
      return {
        key: form.key,
        trend_key: form.trend_key,
        metric: form.trend_metric,
        cluster_method: form.trend_cluster_method,
        top_k: form.top_k,
        seed: form.cluster_seed,
        n_clusters: form.trend_n_clusters,
        n_neighbors: form.trend_n_neighbors,
        resolution: form.trend_resolution,
        linkage: form.trend_linkage,
      }
    if (form.mode === 'trends')
      return {
        key: form.key,
        time_key: form.time_key,
        time_kind: form.time_kind,
        unit: form.unit,
        layer: form.layer,
        window_size: form.window_size,
        step_size: form.step_size,
        features: form.features,
        feature_name_key: form.feature_name_key,
        kernel_stat: form.kernel_stat,
      }
    if (form.mode === 'velocity')
      return {
        key: form.key,
        time_key: form.time_key,
        time_kind: form.time_kind,
        unit: form.unit,
        layer: form.layer,
        window_size: form.window_size,
        step_size: form.step_size,
      }
    return {
      key: form.key,
      coordinate_key: form.coordinate_key,
      time_key: form.time_key,
      time_kind: form.time_kind,
      unit: form.unit,
      branch_probability_key: form.branch_probability_key,
      window_size: form.window_size,
      step_size: form.step_size,
      min_cells_per_window: form.min_cells_per_window,
    }
  }
  async function calculate() {
    let committed = false
    await store.analysisTransaction(async (api) => {
      try {
        const value = await api.command<{ key: string }>('/analysis/time', {
          operation: form.mode,
          options: options(),
        })
        if (!value) return
        committed = true
        form.selected_result = value.key
        const view = await api.read<TimeResultView>(
          `/analysis/time/result?key=${encodeURIComponent(value.key)}`,
        )
        if (api.isCurrent?.() === false) return
        result.value = view
        await refreshAnalysis(api)
        store.notice = '时间结果已计算并应用；绘图与主动保存分别执行。'
      } catch (cause) {
        if (committed)
          throw new Error(
            `计算已完成并保留，展示读取失败；可重新读取结果：${cause instanceof Error ? cause.message : String(cause)}`,
          )
        throw cause
      }
    })
  }
  async function readResult() {
    const key = form.selected_result
    await store.analysisTransaction(async (api) => {
      const value = await api.read<TimeResultView>(
        `/analysis/time/result?key=${encodeURIComponent(key)}`,
      )
      if (api.isCurrent?.() !== false && key === form.selected_result) result.value = value
    })
  }
  async function draw(saved = false) {
    const key = form.selected_result
    await store.analysisTransaction(async (api) => {
      const value = saved
        ? await api.read<Figure>('/analysis/figures/time_plot')
        : await api.command<Figure>('/analysis/plot', {
            kind: 'time_plot',
            options: {
              key,
              coordinate_key: selected.value?.kind === 'palantir' ? form.plot_coordinate_key : null,
              branch: selected.value?.kind === 'palantir' ? form.plot_branch || null : null,
              cluster_heatmaps: selected.value?.kind === 'trend_clusters' && form.cluster_heatmaps,
              ...(selected.value?.kind === 'trends'
                ? {
                    plot_top_n: form.plot_top_n,
                    display_standardize: form.display_standardize,
                    trend_feature: form.trend_feature || null,
                    trend_style: form.trend_style,
                  }
                : {}),
            },
          })
      if (value && api.isCurrent?.() !== false && key === form.selected_result) {
        figure.value = value
        if (!saved && info.value) info.value.saved_plot_key = key
        await refreshAnalysis(api)
      }
    })
  }
  async function download() {
    const key = form.selected_result
    await store.download('time_result', 'scmm-time-result.zip', key)
  }
  useViewState('time_analysis', { search })
  return {
    store,
    selectedFeatures,
    form,
    info,
    result,
    figure,
    search,
    readError,
    selected,
    figureMeta,
    load,
    calculate,
    readResult,
    draw,
    download,
  }
}
