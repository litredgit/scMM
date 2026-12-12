import {
  ref,
  computed,
  watch,
  onMounted,
  onDeactivated,
  onUnmounted,
  nextTick,
  type Ref,
} from 'vue'
import { useWorkspace } from '../../../stores/workspace'
import { request } from '../../../api/client'
import type { AnalysisTransport } from '../../analysis/types'
import { useReadScope } from '../../../api/readScope'
import { saveBlob } from '../../../api/workspaceDownload'
import { normalizeExtractionParams } from '../extractionParameters'

type Binding = {
  reset(): void
  edited(): void
  assigned(value: Record<string, unknown>): void
}
export function useRawParameters(sample: Ref<string>) {
  const store = useWorkspace()
  let binding: Binding | undefined
  function edited() {
    binding?.edited()
  }
  const parameters = ref<Record<string, unknown>>({})
  const effectiveParameters = ref<Record<string, unknown>>({})
  const applicationScope = ref('project')
  function parameterSignature(value: Record<string, unknown>) {
    return JSON.stringify(
      Object.keys(value)
        .sort()
        .map((key) => [key, value[key]]),
    )
  }
  const differsFromCurrent = computed(
    () => parameterSignature(valueParams()) !== parameterSignature(effectiveParameters.value),
  )
  const unapplied = computed(() => {
    const target =
      applicationScope.value === 'sample'
        ? effectiveParameters.value
        : (store.project?.manifest.parameters ?? {})
    return (
      parameterSignature(valueParams()) !== parameterSignature(target) ||
      strategy.value !== store.project?.manifest.feature_strategy ||
      mergePpm.value !== Number(store.project?.manifest.feature_merge_ppm ?? 10) ||
      autoRanges.value !== Boolean(store.project?.manifest.auto_ranges ?? true)
    )
  })
  watch(
    [unapplied, effectiveParameters],
    () => {
      store.drafts['提取参数'] =
        Object.keys(effectiveParameters.value).length > 0 && unapplied.value
    },
    { deep: true },
  )
  const preferences = ref<{ presets: Record<string, number>; selected: string }>(),
    preset = ref(''),
    presetText = ref('')
  const preferencesError = ref('')
  const preferencesLoading = ref(false)
  const preferenceScope = useReadScope(
    () => store.current?.workspace_id,
    () => {
      if (!preferences.value && !store.busy) void loadPreferences()
    },
  )
  let preferenceRead: { accept: () => boolean; promise: Promise<void> } | undefined
  const strategy = ref('shared'),
    mergePpm = ref(10),
    autoRanges = ref(true)
  let parameterGeneration = 0
  const unsupportedParameters = computed(() => {
    const item = samples.value.find((s) => s.id === sample.value)
    return (item?.parameters ?? store.project?.manifest.parameters)?.extraction_method !== 'snr_v1'
  })
  const samples = computed(() => store.project?.manifest.samples ?? [])
  const basic = [
    'ref_mz',
    'rt_range',
    'frame_range',
    'mz_min',
    'mz_max',
    'cell_snr',
    'cell_min_signal',
    'feature_snr_threshold',
    'max_zero_frac',
  ]
  const expanded = ref(false)
  const parameterCategory = ref('reference')
  const categories = [
    {
      key: 'reference',
      label: '参考与范围',
      fields: ['reference_mz', 'reference_mode', 'reference_ppm_tol'],
    },
    { key: 'noise', label: '细胞与噪声', fields: ['baseline_filter_size', 'noise_window'] },
    {
      key: 'spectrum',
      label: '合谱与对齐',
      fields: [
        'ppm_tol',
        'eic_method',
        'resolution',
        'resample_points_per_fwhm',
        'ms_peak_snr_threshold',
      ],
    },
    { key: 'merge', label: '样本合并', fields: [] },
    { key: 'resources', label: '计算资源', fields: ['n_jobs', 'feature_block_size'] },
    { key: 'presets', label: '参考预设', fields: [] },
  ]
  const category = computed(() => categories.find((item) => item.key === parameterCategory.value)!)
  function navigateCategory(event: KeyboardEvent) {
    const index = categories.findIndex((item) => item.key === parameterCategory.value)
    const target =
      event.key === 'ArrowRight'
        ? (index + 1) % categories.length
        : event.key === 'ArrowLeft'
          ? (index + categories.length - 1) % categories.length
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? categories.length - 1
              : -1
    if (target < 0) return
    event.preventDefault()
    parameterCategory.value = categories[target]!.key
    void nextTick(() =>
      document.getElementById(`parameter-tab-${parameterCategory.value}`)?.focus(),
    )
  }
  function valueParams() {
    try {
      return normalizeExtractionParams(parameters.value)
    } catch {
      return { ...parameters.value }
    }
  }
  function exportParameters() {
    saveBlob(
      new Blob(
        [
          JSON.stringify(
            {
              schema_version: 1,
              format: 'scmm-extraction-parameters',
              parameters: valueParams(),
              strategy: strategy.value,
              merge_ppm: mergePpm.value,
              auto_ranges: autoRanges.value,
            },
            null,
            2,
          ),
        ],
        { type: 'application/json' },
      ),
      'scmm-extraction-parameters.json',
    )
  }
  async function importParameters(file: File) {
    const project = store.project?.path
    const workspace = store.current?.workspace_id
    try {
      if (file.size > 200_000) throw new Error('提取参数文件须小于 200 KB。')
      const source = JSON.parse(await file.text())
      if (project !== store.project?.path || workspace !== store.current?.workspace_id) return
      if (
        source?.schema_version !== 1 ||
        source.format !== 'scmm-extraction-parameters' ||
        !source.parameters ||
        typeof source.parameters !== 'object' ||
        Array.isArray(source.parameters) ||
        !['shared', 'independent', 'list'].includes(source.strategy) ||
        typeof source.merge_ppm !== 'number' ||
        !Number.isFinite(source.merge_ppm) ||
        source.merge_ppm < 0 ||
        typeof source.auto_ranges !== 'boolean' ||
        Object.keys(source.parameters).some(
          (key) => key !== 'method_plugins' && !(key in effectiveParameters.value),
        )
      )
        throw new Error('此文件不符合当前 scMM 提取参数格式。')
      if (source.strategy === 'list' && !store.project?.manifest.feature_list_id)
        throw new Error('当前项目未配置 m/z 清单，无法使用清单特征策略。')
      const next = { ...effectiveParameters.value, ...source.parameters }
      parameters.value = {
        ...next,
        reference_mz: Array.isArray(next.reference_mz)
          ? next.reference_mz.join(', ')
          : next.reference_mz,
      }
      strategy.value = source.strategy
      mergePpm.value = source.merge_ppm
      autoRanges.value = source.auto_ranges
      edited()
      store.notice = '参数已加载为草稿。核对当前样本、参考离子和特征来源后应用。'
    } catch (reason) {
      store.error = reason instanceof Error ? reason.message : '无法读取提取参数。'
    }
  }
  function assignParams(value: Record<string, unknown>) {
    effectiveParameters.value = { ...value }
    parameters.value = {
      ...value,
      extraction_method: 'snr_v1',
      reference_mz: Array.isArray(value.reference_mz)
        ? value.reference_mz.join(', ')
        : value.reference_mz,
    }
    binding?.assigned(parameters.value)
  }
  let parameterLoaded = false
  let parameterDraft = parameterSignature(parameters.value)
  const parameterReads = useReadScope(
    () => [store.current?.workspace_id, store.project?.path, sample.value],
    () => {
      if (!parameterLoaded) void readParameters()
    },
  )
  async function readParameters(api: AnalysisTransport = store) {
    const token = ++parameterGeneration
    const ticket = parameterReads.begin()
    const accept = () => ticket() && token === parameterGeneration
    if (!store.project || !accept()) return
    const draft = parameterDraft
    const path = `/parameters${sample.value ? `?sample_id=${sample.value}` : ''}`
    const data =
      api === store
        ? await store.read<Record<string, unknown>>(path, undefined, accept)
        : await api.read<Record<string, unknown>>(path)
    if (!data || !accept()) return
    effectiveParameters.value = { ...data }
    parameterLoaded = true
    if (draft === parameterSignature(parameters.value)) assignParams(data)
  }
  async function loadParameters(api: AnalysisTransport = store) {
    binding?.reset()
    parameterLoaded = false
    parameterDraft = parameterSignature(parameters.value)
    effectiveParameters.value = {}
    await readParameters(api)
  }
  async function apply() {
    let normalized: Record<string, unknown>
    try {
      normalized = normalizeExtractionParams(parameters.value)
    } catch (cause) {
      store.error = cause instanceof Error ? cause.message : String(cause)
      return
    }
    await store.analysisTransaction(async (api) => {
      await api.mutate(
        '/parameters',
        {
          parameters: normalized,
          sample_id: applicationScope.value === 'sample' ? sample.value : null,
          strategy: strategy.value,
          merge_ppm: mergePpm.value,
          auto_ranges: autoRanges.value,
          cell_type: preset.value || null,
        },
        'PUT',
      )
      try {
        const current = await api.read<Record<string, unknown>>(
          `/parameters${sample.value ? `?sample_id=${sample.value}` : ''}`,
        )
        if (current) {
          effectiveParameters.value = current
          const hasOverride = !!samples.value.find((s) => s.id === sample.value)?.parameters
          if (applicationScope.value === 'sample' || !hasOverride) assignParams(current)
          parameterLoaded = true
        }
        edited()
        store.notice = '提取参数已应用；旧提取结果不会自动更新。'
      } catch (cause) {
        if (api.isCurrent?.() !== false)
          store.error = `参数已应用；读取生效值失败，请刷新核对。${cause instanceof Error ? cause.message : String(cause)}`
      }
    })
  }
  async function clearParameters() {
    await store.analysisTransaction(async (api) => {
      await api.mutate('/parameters/clear', { sample_id: sample.value })
      await loadParameters(api)
    })
  }
  async function loadPreferences() {
    if (preferenceRead?.accept()) return preferenceRead.promise
    const accept = preferenceScope.begin()
    if (!accept()) return
    preferencesLoading.value = true
    preferencesError.value = ''
    const promise = (async () => {
      try {
        const value = await store.readResource<NonNullable<typeof preferences.value>>(
          '/preferences',
          {
            accept,
            onError(cause) {
              preferencesError.value = `读取参考预设失败：${cause instanceof Error ? cause.message : String(cause)}`
            },
          },
        )
        if (!accept() || !value) return
        preferences.value = value
        if (!preset.value)
          preset.value = String(store.project?.manifest.cell_type ?? value.selected ?? '')
        if (!presetText.value) presetText.value = JSON.stringify(value.presets, null, 2)
      } finally {
        if (accept()) preferencesLoading.value = false
      }
    })()
    preferenceRead = { accept, promise }
    try {
      await promise
    } finally {
      if (preferenceRead?.promise === promise) preferenceRead = undefined
    }
  }
  onMounted(() => void loadPreferences())
  onDeactivated(() => {
    preferencesLoading.value = false
  })
  onUnmounted(() => {
    delete store.drafts['提取参数']
  })
  watch(
    () => store.busy,
    (busy) => {
      if (!busy && !preferences.value && preferenceScope.isActive()) void loadPreferences()
    },
  )
  async function savePresets() {
    await store.run(
      async () => {
        preferenceScope.invalidate()
        preferencesLoading.value = false
        preferencesError.value = ''
        preferences.value = await request('/preferences', {
          method: 'PUT',
          body: { presets: JSON.parse(presetText.value), selected: preset.value },
        })
      },
      '全局预设已保存；已有项目参数由明确应用决定。',
      { label: '保存参考预设', phase: 'submitting' },
    )
  }
  function connect(value: Binding) {
    binding = value
    let lastProject = ''
    watch(
      [() => store.project?.path, sample],
      ([projectPath, currentSample], prev) => {
        const projectChanged = projectPath !== lastProject
        if (projectChanged) {
          lastProject = projectPath ?? ''
          expanded.value = false
          parameterCategory.value = 'reference'
          strategy.value = store.project?.manifest.feature_strategy ?? 'shared'
          mergePpm.value = Number(store.project?.manifest.feature_merge_ppm ?? 10)
          autoRanges.value = Boolean(store.project?.manifest.auto_ranges ?? true)
          preset.value = String(
            store.project?.manifest.cell_type ?? preferences.value?.selected ?? '',
          )
          const nextSample = samples.value[0]?.id ?? ''
          if (currentSample !== nextSample) {
            sample.value = nextSample
            return
          }
        }
        if (projectChanged || currentSample !== prev?.[1]) {
          const item = samples.value.find((s) => s.id === sample.value)
          applicationScope.value = item?.parameters ? 'sample' : 'project'
          parameters.value = {}
          void loadParameters()
        }
      },
      { immediate: true },
    )
  }

  return {
    parameters,
    effectiveParameters,
    applicationScope,
    differsFromCurrent,
    unapplied,
    preferences,
    preferencesError,
    preferencesLoading,
    loadPreferences,
    preset,
    presetText,
    strategy,
    mergePpm,
    autoRanges,
    unsupportedParameters,
    samples,
    basic,
    expanded,
    parameterCategory,
    categories,
    category,
    navigateCategory,
    valueParams,
    assignParams,
    apply,
    clearParameters,
    edited,
    savePresets,
    exportParameters,
    importParameters,
    connect,
  }
}
