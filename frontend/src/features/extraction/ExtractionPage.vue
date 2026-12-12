<script setup lang="ts">
import { displayName } from '../../help/labels'
import { useCellPreview } from '../raw/composables/useCellPreview'
import { normalizeExtractionParams } from '../raw/extractionParameters'
import ProcessingFields from '../raw/ProcessingFields.vue'
import MatrixDownload from '../../components/MatrixDownload.vue'
import { formatTime } from '../../help/time'
import { useViewState } from '../../api/viewState'
import { serialPolling } from '../../api/polling'
import { useWorkspaceReads } from '../../api/workspaceReads'
import { ref, shallowRef, computed, watch, onUnmounted, onActivated, onDeactivated } from 'vue'
import type { Batch, Figure } from '../../api/types'
import type { AnalysisTransport } from '../analysis/types'
import { useWorkspace } from '../../stores/workspace'
import PlotView from '../../components/PlotView.vue'
import CellWindowPlot from '../spectra/CellWindowPlot.vue'
import TrashAction from '../../components/TrashAction.vue'
import BatchComparison from './BatchComparison.vue'
import BatchSpectrum from './BatchSpectrum.vue'
import FeatureSource from './FeatureSource.vue'
import PreflightSamples from './PreflightSamples.vue'
import SampleParameterMatrix from './SampleParameterMatrix.vue'
const store = useWorkspace()
const featureSourcePending = ref(false)
const auditOrder = ref('original')
const auditRows = computed(() => {
  const rows = selected.value?.samples ?? []
  const key = auditOrder.value
  if (key === 'original') return rows
  if (key === 'failed')
    return [...rows].sort((a, b) => Number(b.status === 'failed') - Number(a.status === 'failed'))
  return [...rows].sort(
    (a, b) =>
      ((key === 'cells' ? a.cells : a.features) ?? Infinity) -
      ((key === 'cells' ? b.cells : b.features) ?? Infinity),
  )
})
const auditRange = computed(() => {
  const rows = auditRows.value.filter((row) => row.status === 'succeeded')
  return (['cells', 'features'] as const).map((key) => {
    const numbers = rows.flatMap((r) => (r[key] === undefined ? [] : [r[key]!]))
    return numbers.length ? Math.min(...numbers) + '–' + Math.max(...numbers) : '—'
  })
})
const reviewPhase = ref('')
const counts = computed(() => {
  const samples = selected.value?.samples ?? []
  return {
    total: samples.length || store.project?.manifest.samples.length || 0,
    success: samples.filter((s) => s.status === 'succeeded').length,
    failed: samples.filter((s) => s.status === 'failed').length,
    waiting: samples.filter((s) => s.status === 'waiting' || s.status === 'queued').length,
  }
})
const signalSample = ref(''),
  signalFigure = shallowRef<Figure>()
const signalTic = ref(false)
async function loadSignal() {
  signalFigure.value = undefined
  const result = await signalScope.run((read) =>
    read<{ value: { figure: Figure } }>('/extraction/signal', {
      path: path.value,
      sample_id: signalSample.value,
      show_tic: signalTic.value,
    }),
  )
  if (result) signalFigure.value = result.value.figure
}

const batchList = ref<Batch[]>([]),
  path = ref(''),
  included = ref<string[]>([]),
  checked = ref<Record<string, unknown>>(),
  figures = shallowRef<Figure[]>([])
const preparations = ref<Batch[]>([])
const prepared = computed(() => preparations.value[0])
const featureDecisions = ref<Record<string, Record<string, number[]>>>({})
const excluded = computed({
  get: () => featureDecisions.value[prepared.value?.path ?? ''] ?? {},
  set: (value) => {
    if (prepared.value)
      featureDecisions.value = { ...featureDecisions.value, [prepared.value.path]: value }
  },
})
const zeroPercent = ref<number | ''>('')
const zeroLimit = computed(() => (zeroPercent.value === '' ? null : zeroPercent.value / 100))
const zeroLimitValid = computed(
  () => zeroLimit.value === null || (zeroLimit.value >= 0 && zeroLimit.value <= 1),
)
const previewSample = ref('')
const previewFigure = shallowRef<Figure>()
const previewable = computed(
  () =>
    prepared.value?.samples.filter(
      (row) =>
        row.status === 'prepared' && (prepared.value?.spectrum_sha256 || row.spectrum_sha256),
    ) ?? [],
)
watch(previewable, (rows) => {
  if (!rows.some((row) => row.id === previewSample.value)) previewSample.value = rows[0]?.id ?? ''
})
const cellPreview = useCellPreview({
  sample: previewSample,
  preparation: () => ({
    prepared_path: prepared.value?.path,
    excluded: excluded.value,
    max_zero_frac: zeroLimit.value,
  }),
  invalidate: () => {
    previewFigure.value = undefined
  },
  collected: (result) => {
    previewFigure.value = result.figure
  },
})
const { job: previewJob, jobNote: previewNote, startPreview } = cellPreview
watch(
  [previewSample, excluded, zeroLimit, () => prepared.value?.path, () => store.project?.path],
  cellPreview.edited,
)

const spectrumFields = [
  'mz_min',
  'mz_max',
  'rt_range',
  'frame_range',
  'resolution',
  'resample_points_per_fwhm',
  'ms_peak_snr_threshold',
]
const spectrumSettingsSample = ref('')
const spectrumParameters = ref<Record<string, unknown>>({})
const sampleSpectrumFields = computed(() =>
  spectrumSettingsSample.value && store.project?.manifest.feature_strategy !== 'independent'
    ? ['rt_range', 'frame_range']
    : spectrumFields,
)
watch(
  () => store.project?.path,
  () => {
    spectrumSettingsSample.value = ''
  },
)
const spectrumSettingsScope = useWorkspaceReads(
  () => spectrumSettingsSample.value,
  () => void loadSpectrumParameters(),
)
const { loading: loadingSpectrumParameters, error: spectrumParameterError } = spectrumSettingsScope
const spectrumConfiguration = computed(() => {
  const manifest = store.project?.manifest
  if (!manifest) return ''
  const fields = (values: Record<string, unknown>) => spectrumFields.map((key) => values[key])
  return JSON.stringify([
    manifest.feature_strategy,
    manifest.feature_list_id,
    manifest.auto_ranges,
    fields(manifest.parameters),
    manifest.samples.map((sample) => [
      sample.id,
      sample.path,
      fields(sample.parameters ?? manifest.parameters),
    ]),
  ])
})
const preparationConfigurations = ref<Record<string, string>>({})
const preparationStale = computed(() => {
  const key = prepared.value?.path
  return (
    !!key &&
    key in preparationConfigurations.value &&
    preparationConfigurations.value[key] !== spectrumConfiguration.value
  )
})
async function loadSpectrumParameters() {
  spectrumParameters.value = {}
  if (!store.project) return
  const query = spectrumSettingsSample.value
    ? '?' + new URLSearchParams({ sample_id: spectrumSettingsSample.value })
    : ''
  const values = await spectrumSettingsScope.run((read) =>
    read<Record<string, unknown>>('/parameters' + query),
  )
  if (values) spectrumParameters.value = values
}
watch(
  () => [store.project?.path, spectrumSettingsSample.value, store.current?.revision],
  loadSpectrumParameters,
  { immediate: true },
)
async function applySpectrumParameters() {
  if (loadingSpectrumParameters.value || !Object.keys(spectrumParameters.value).length) return
  await store.mutate(
    '/parameters',
    {
      sample_id: spectrumSettingsSample.value || null,
      parameters: spectrumParameters.value,
    },
    'PUT',
    '合谱参数已应用，请生成叠加谱。',
  )
}
const signalScope = useWorkspaceReads(
  () => [path.value, signalSample.value, signalTic.value],
  () => {
    if (signalSample.value && !signalFigure.value) void loadSignal()
  },
)
const { loading: signalLoading, error: signalError } = signalScope
const checkedSamples = computed(
  () =>
    (checked.value?.samples ?? []) as {
      id: string
      name: string
      parameter_source: string
      parameters: { mz_min: number; mz_max: number; ref_mz: number }
    }[],
)
watch(
  signalSample,
  () => {
    signalFigure.value = undefined
  },
  { flush: 'sync' },
)
const selections = ref<Record<string, { ids: string[]; initialized: boolean }>>({})
function rememberSelection() {
  if (path.value) selections.value[path.value] = { ids: [...included.value], initialized: true }
}
function selectAllSuccesses() {
  included.value = (selected.value?.samples ?? [])
    .filter((s) => s.status === 'succeeded')
    .map((s) => s.id)
  rememberSelection()
}
function clearSelection() {
  included.value = []
  rememberSelection()
}
const selected = computed(() => batchList.value.find((b) => b.path === path.value))
const active = computed(() =>
  [...batchList.value, ...preparations.value].some((b) => ['queued', 'running'].includes(b.status)),
)
function label(status: string) {
  return (
    (
      {
        completed: '处理结束，请审核',
        queued: '排队',
        running: '处理中',
        succeeded: '成功',
        failed: '失败',
        stopped: '已停止',
        interrupted: '已中断',
        waiting: '等待',
        skipped: '已跳过',
      } as Record<string, string>
    )[status] ?? status
  )
}
async function refresh(isCurrent: () => boolean) {
  if (!store.project) return
  const result = await store.refreshBatches()
  if (!result || !isCurrent()) return
  preparations.value = result.filter((batch) => batch.prepare_only)
  const extractions = result.filter((batch) => !batch.prepare_only)
  batchList.value = extractions
  const running = result.find((b) => ['queued', 'running'].includes(b.status))
  if (running) store.task = `提取：${running.message}`
  else if (store.task.startsWith('提取：')) store.task = '提取已结束，等待人工审核'
  if (!extractions.some((b) => b.path === path.value)) path.value = extractions[0]?.path ?? ''
  const batch = selected.value
  if (
    batch &&
    !['queued', 'running'].includes(batch.status) &&
    !selections.value[path.value]?.initialized
  ) {
    included.value = batch.samples.filter((s) => s.status === 'succeeded').map((s) => s.id)
    rememberSelection()
  } else
    included.value = included.value.filter((id) =>
      batch?.samples.some((s) => s.id === id && s.status === 'succeeded'),
    )
  if (!active.value) polling.stop()
}
const polling = serialPolling(refresh, 2000, (cause) => {
  store.error = cause instanceof Error ? cause.message : String(cause)
})
let pageActive = true
function refreshBatches() {
  if (!pageActive || !store.project) return Promise.resolve()
  polling.start(false)
  return polling.refresh()
}
watch(path, () => {
  signalFigure.value = undefined
  signalSample.value = ''
  included.value = [...(selections.value[path.value]?.ids ?? [])]
  const batch = selected.value
  if (
    batch &&
    !['queued', 'running'].includes(batch.status) &&
    !selections.value[path.value]?.initialized
  ) {
    included.value = batch.samples.filter((s) => s.status === 'succeeded').map((s) => s.id)
    rememberSelection()
  }
  figures.value = []
})
watch(
  () => store.current?.revision,
  () => {
    if (!applyingParameters.value && checked.value) {
      if (pendingCount.value) preflightStale.value = true
      else checked.value = undefined
    }
    figures.value = []
  },
)
onActivated(() => {
  if (pageActive) return
  pageActive = true
  void refreshBatches()
})
onDeactivated(() => {
  pageActive = false
  polling.stop()
})
onUnmounted(() => {
  pageActive = false
  polling.stop()
  delete store.drafts['逐样本提取参数']
})
async function preflight() {
  checked.value = await store.inspect('/extraction/preflight')
}
function downloadPreflight() {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(checked.value, null, 2)], { type: 'application/json' }),
  )
  const link = document.createElement('a')
  link.href = url
  link.download = 'preflight.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function start(retry = false) {
  if (Object.keys(pendingParameters.value).length) return
  await submitExtraction(retry)
}
async function submitExtraction(retry = false) {
  const result = await store.command<{ path: string }>('/extraction/start', {
    retry_path: retry ? path.value : null,
    ...(!retry && {
      prepared_path: prepared.value?.path,
      excluded: excluded.value,
      max_zero_frac: zeroLimit.value,
    }),
  })
  if (result) {
    await refreshBatches()
    path.value = result.path
  }
}
async function prepareSpectrum() {
  const result = await store.command<{ path: string }>('/extraction/start', { prepare_only: true })
  if (result) {
    preparationConfigurations.value = {
      ...preparationConfigurations.value,
      [result.path]: spectrumConfiguration.value,
    }
    await refreshBatches()
  }
}
async function stopPreparation() {
  if (prepared.value) await store.mutate('/extraction/stop', { path: prepared.value.path })
}
const reviewBuilt = ref(false)
async function review(compare = false) {
  await store.analysisTransaction(async (api) => {
    reviewPhase.value = compare
      ? '正在读取所选样本并生成 QC 对比…'
      : '正在合并所选样本并建立当前数据集…'
    try {
      const value = await api.command<{ figures: Figure[] } | null>('/extraction/review', {
        path: path.value,
        ids: included.value,
        compare,
      })
      if (compare && value) figures.value = value.figures
      else if (!compare) {
        reviewBuilt.value = true
        store.notice = '当前数据集已建立，可前往特征注释或数据检查。项目仍需主动保存。'
      }
    } finally {
      reviewPhase.value = ''
    }
  })
}
const parameterDrafts = ref<Record<string, Record<string, unknown>>>({})
const parameterSample = ref('')
const appliedParameters = ref<Record<string, string>>({})
const pendingParameters = computed(() =>
  Object.fromEntries(
    Object.entries(parameterDrafts.value).filter(
      ([id, values]) => JSON.stringify(values) !== appliedParameters.value[id],
    ),
  ),
)
const pendingCount = computed(() => Object.keys(pendingParameters.value).length)
watch(pendingCount, (count) => {
  store.drafts['逐样本提取参数'] = count > 0
})
async function applyAndStart() {
  let startedPath = ''
  await store.analysisTransaction(async (api) => {
    applyingParameters.value = true
    try {
      if (!(await applyParameterEdits(api))) return
      const result = await api.command<{ path: string }>('/extraction/start', {
        prepared_path: prepared.value?.path,
        excluded: excluded.value,
        max_zero_frac: zeroLimit.value,
      })
      if (result) startedPath = result.path
    } finally {
      applyingParameters.value = false
    }
  })
  if (startedPath) {
    await refreshBatches()
    path.value = startedPath
  }
}
function markApplied(edits: Record<string, unknown>) {
  for (const [key, values] of Object.entries(edits))
    appliedParameters.value[key] = JSON.stringify(values)
}
const comparisonPage = ref(0)
const compareParameters = ref(false)
const parameterSections = [
  { title: '参考离子', fields: ['ref_mz', 'reference_mz', 'reference_mode', 'reference_ppm_tol'] },
  {
    title: '细胞识别与噪声',
    fields: ['cell_snr', 'cell_min_signal', 'baseline_filter_size', 'noise_window'],
  },
  { title: '特征保留', fields: ['feature_snr_threshold', 'max_zero_frac'] },
  { title: '定量匹配', fields: ['ppm_tol', 'eic_method'] },
  { title: '计算资源', fields: ['n_jobs', 'feature_block_size'] },
]
const comparisonSection = ref(parameterSections[0]!.title)
const comparisonFields = computed(
  () =>
    parameterSections.find((section) => section.title === comparisonSection.value)?.fields ?? [],
)
const parameterIds = computed(() => Object.keys(parameterDrafts.value))
const parameterKeys = computed(() => parameterSections.flatMap((section) => section.fields))
const copyField = ref('')
const applyingParameters = ref(false)
function editSampleParameters(id: string) {
  parameterSample.value = id
  compareParameters.value = false
}
function displayParameter(value: unknown): string {
  if (value == null) return '—'
  if (Array.isArray(value)) return value.length ? value.map(displayParameter).join(' / ') : '空'
  if (typeof value === 'number') {
    return value.toLocaleString('en-US', { useGrouping: false, maximumSignificantDigits: 21 })
  }
  if (value === 'union') return '任一'
  if (value === 'intersection') return '全部'
  return String(value)
}
const preflightStale = ref(false)
const parameterRows = computed(() =>
  Object.entries(parameterDrafts.value).slice(
    comparisonPage.value * 25,
    (comparisonPage.value + 1) * 25,
  ),
)
const sampleNames = computed(() =>
  Object.fromEntries((store.project?.manifest.samples ?? []).map((row) => [row.id, row.name])),
)
watch(
  checked,
  (value) => {
    comparisonPage.value = 0
    preflightStale.value = false
    parameterDrafts.value = Object.fromEntries(
      ((value?.samples ?? []) as Record<string, unknown>[]).map((row) => [
        String(row.id ?? row.sample_id ?? ''),
        JSON.parse(JSON.stringify(row.parameters ?? {})) as Record<string, unknown>,
      ]),
    )
    appliedParameters.value = {}
    markApplied(parameterDrafts.value)
    if (!parameterIds.value.includes(parameterSample.value))
      parameterSample.value = parameterIds.value[0] ?? ''
  },
  { flush: 'sync' },
)
function showSignal(id: string) {
  signalSample.value = signalSample.value === id ? '' : id
  if (signalSample.value) void loadSignal()
}
async function saveParameters(id?: string) {
  await store.analysisTransaction(async (api) => {
    applyingParameters.value = true
    try {
      if (await applyParameterEdits(api, id)) store.notice = '逐样本参数已应用，请重新预检。'
    } finally {
      applyingParameters.value = false
    }
  })
}
async function applyParameterEdits(api: AnalysisTransport, id?: string) {
  const edits: Record<string, Record<string, unknown>> = {}
  const expected: Record<string, Record<string, unknown>> = {}
  for (const [key, draft] of Object.entries(pendingParameters.value)) {
    if (id && key !== id) continue
    const baseline = normalizeExtractionParams(JSON.parse(appliedParameters.value[key] ?? '{}'))
    const values = normalizeExtractionParams(draft)
    const changed = parameterKeys.value.filter(
      (field) => JSON.stringify(values[field]) !== JSON.stringify(baseline[field]),
    )
    if (!changed.length) {
      markApplied({ [key]: draft })
      continue
    }
    edits[key] = Object.fromEntries(changed.map((field) => [field, values[field]]))
    expected[key] = Object.fromEntries(changed.map((field) => [field, baseline[field]]))
  }
  if (!Object.keys(edits).length) return false
  const updated = await api.mutate('/parameters/rows', { edits, expected }, 'PUT')
  if (!updated || api.isCurrent?.() === false) return false
  const manifest = updated.project?.manifest
  for (const sample of manifest?.samples ?? []) {
    if (!(sample.id in edits) || !sample.parameters) continue
    const values = { ...sample.parameters }
    if (manifest?.parameters.method_plugins)
      values.method_plugins = manifest.parameters.method_plugins
    parameterDrafts.value[sample.id] = values
    markApplied({ [sample.id]: values })
  }
  preflightStale.value = true
  return true
}
function copyParameters(id: string, field?: string) {
  for (const key of Object.keys(parameterDrafts.value)) {
    if (field)
      parameterDrafts.value[key]![field] = JSON.parse(
        JSON.stringify(parameterDrafts.value[id]![field]),
      )
    else parameterDrafts.value[key] = JSON.parse(JSON.stringify(parameterDrafts.value[id]!))
  }
}
watch(
  () => store.project?.path,
  () => {
    polling.stop()
    selections.value = {}
    path.value = ''
    included.value = []
    checked.value = undefined
    figures.value = []
    batchList.value = []
    preparations.value = []
    zeroPercent.value = ''
    featureDecisions.value = {}
    preparationConfigurations.value = {}
    signalSample.value = ''
    signalFigure.value = undefined
    previewFigure.value = undefined
    spectrumParameters.value = {}
    parameterDrafts.value = {}
    appliedParameters.value = {}
    void refreshBatches()
  },
  { immediate: true },
)
useViewState('extraction', {
  path,
  included,
  checked,
  parameterDrafts,
  appliedParameters,
  parameterSample,
  comparisonSection,
  comparisonPage,
  copyField,
  compareParameters,
  preflightStale,
  signalSample,
  selections,
  featureDecisions,
  preparationConfigurations,
  zeroPercent,
})
</script>
<template>
  <section v-if="store.project" class="extraction-workspace" :class="{ 'has-batch': selected }">
    <div class="page-title">
      <div>
        <h1>提取</h1>
      </div>
    </div>
    <details class="card extraction-preparation" open>
      <summary>新建提取批次</summary>
      <h3>1. 叠加谱与选峰</h3>
      <FeatureSource v-model:pending="featureSourcePending" :active="active" />
      <details>
        <summary>合谱与寻峰参数</summary>
        <label>
          应用范围
          <select v-model="spectrumSettingsSample">
            <option value="">项目默认</option>
            <option
              v-for="sample in store.project.manifest.samples"
              :key="sample.id"
              :value="sample.id"
            >
              {{ sample.name }}
            </option>
          </select>
        </label>
        <ProcessingFields
          v-model="spectrumParameters"
          :fields="sampleSpectrumFields"
          :disabled="store.busy || active"
          aria-prefix="叠加谱"
        />
        <p v-if="loadingSpectrumParameters" role="status">正在读取合谱参数…</p>
        <p v-if="spectrumParameterError" role="alert">
          {{ spectrumParameterError }}
          <button class="preview" @click="loadSpectrumParameters">重试</button>
        </p>
        <button
          class="primary"
          :disabled="
            store.busy ||
            active ||
            loadingSpectrumParameters ||
            !Object.keys(spectrumParameters).length
          "
          :title="
            store.busy || active
              ? '当前有任务运行，请稍后'
              : !Object.keys(spectrumParameters).length
                ? '正在等待合谱参数加载'
                : ''
          "
          @click="applySpectrumParameters"
        >
          应用合谱参数
        </button>
      </details>
      <div class="actions">
        <button
          class="primary"
          :disabled="
            store.busy ||
            active ||
            featureSourcePending ||
            !!pendingCount ||
            !store.project.manifest.samples.length
          "
          :title="
            !store.project.manifest.samples.length
              ? '请先登记原始样本'
              : pendingCount
                ? '存在未完成的前置任务'
                : featureSourcePending
                  ? '特征来源尚未就绪'
                  : store.busy || active
                    ? '当前有任务运行'
                    : ''
          "
          @click="prepareSpectrum"
        >
          生成叠加谱
        </button>
        <span v-if="prepared" role="status">{{ prepared.message }}</span>
        <button
          v-if="prepared && ['queued', 'running'].includes(prepared.status)"
          class="restore"
          :disabled="store.busy || prepared.stop_requested"
          @click="stopPreparation"
        >
          停止合谱
        </button>
      </div>
      <BatchSpectrum
        v-if="prepared?.status === 'completed'"
        :key="prepared.path"
        :batch="prepared"
        v-model:excluded="excluded"
      />
      <h3>2. 按所选峰提取细胞</h3>
      <p v-if="preparationStale" class="state-note">合谱输入已变更，请重新生成叠加谱。</p>
      <div v-if="previewable.length" class="actions">
        <label
          >预览样本
          <select v-model="previewSample" aria-label="提取预览样本">
            <option v-for="row in previewable" :key="row.id" :value="row.id">{{ row.name }}</option>
          </select>
        </label>
        <button
          class="preview"
          :disabled="
            store.busy ||
            !!previewJob ||
            !!pendingCount ||
            preparationStale ||
            featureSourcePending ||
            !zeroLimitValid
          "
          @click="startPreview"
        >
          按所选峰预览细胞
        </button>
        <button v-if="previewFigure" @click="previewFigure = undefined">收起预览</button>
        <span v-if="previewNote" role="status">{{ previewNote }}</span>
      </div>
      <CellWindowPlot v-if="previewFigure" :figure="previewFigure" name="extraction-cell-preview" />
      <div class="actions">
        <label class="inline-field"
          >最大允许零值比例 (%)
          <input
            v-model.number="zeroPercent"
            aria-label="本批次最大允许零值比例"
            type="number"
            min="0"
            max="100"
            step="any"
            placeholder="沿用样本设置"
          />
        </label>
        <button
          class="preview"
          :disabled="store.busy || featureSourcePending || !store.project.manifest.samples.length"
          @click="preflight"
        >
          检查参数与输入</button
        ><button
          v-if="!pendingCount"
          class="primary"
          :disabled="
            store.busy ||
            active ||
            featureSourcePending ||
            !zeroLimitValid ||
            preparationStale ||
            prepared?.status !== 'completed' ||
            !store.project.manifest.samples.some((sample) => sample.path)
          "
          :title="
            !store.project.manifest.samples.some((sample) => sample.path)
              ? '请先登记原始样本'
              : prepared?.status !== 'completed'
                ? '请先完成步骤 1 生成叠加谱'
                : preparationStale
                  ? '合谱输入已变更，请重新生成叠加谱'
                  : !zeroLimitValid
                    ? '零值比例须在 0–100 之间'
                    : ''
          "
          @click="start()"
        >
          开始提取
        </button>
        <template v-else>
          <span role="status">{{ pendingCount }} 个样本的参数待应用</span>
          <button
            class="primary"
            :disabled="
              store.busy ||
              active ||
              featureSourcePending ||
              preparationStale ||
              prepared?.status !== 'completed' ||
              !zeroLimitValid
            "
            @click="applyAndStart"
          >
            应用并开始提取
          </button>
        </template>
      </div>
      <template v-if="checked">
        <SampleParameterMatrix
          v-model:compare-parameters="compareParameters"
          v-model:parameter-sample="parameterSample"
          v-model:copy-field="copyField"
          v-model:comparison-section="comparisonSection"
          v-model:comparison-page="comparisonPage"
          :busy="store.busy"
          :active="active"
          :parameter-ids="parameterIds"
          :parameter-keys="parameterKeys"
          :parameter-sections="parameterSections"
          :parameter-drafts="parameterDrafts"
          :samples="store.project.manifest.samples"
          :sample-names="sampleNames"
          :comparison-fields="comparisonFields"
          :parameter-rows="parameterRows"
          :display-parameter="displayParameter"
          @save-parameters="saveParameters"
          @copy-parameters="copyParameters"
          @edit-sample-parameters="editSampleParameters"
        />
        <p v-if="preflightStale" class="state-note">参数已变更，请重新检查参数与输入。</p>
        <button class="save" :disabled="preflightStale" @click="downloadPreflight">
          下载预检 JSON
        </button>
        <PreflightSamples :samples="checkedSamples" />
      </template>
    </details>
    <div class="card batch-task-panel">
      <div class="section-heading">
        <h2>项目任务</h2>
      </div>
      <div class="batch-toolbar">
        <label class="field"
          ><FieldLabel name="处理批次" /><select
            aria-label="处理批次"
            v-model="path"
            :disabled="store.busy"
          >
            <option value="" disabled>暂无批次</option>
            <option v-for="b in batchList" :key="b.path" :value="b.path">
              {{ formatTime(b.created_at) }} · {{ label(b.status) }} ·
              {{ b.path.split('/').at(-2) }}
            </option>
          </select></label
        >
        <button @click="refreshBatches" :disabled="store.busy">刷新批次</button>
        <MatrixDownload
          v-if="selected"
          :key="`${path}:${selected.status}`"
          source="extracted"
          compact
          :batch-path="path"
          embedded
        />
        <template v-if="selected">
          <div class="actions">
            <button
              v-if="counts.failed || ['failed', 'stopped', 'interrupted'].includes(selected.status)"
              class="restore"
              :disabled="store.busy || active || featureSourcePending || !!pendingCount"
              @click="start(true)"
            >
              重试失败批次
            </button>
            <button
              v-if="['queued', 'running'].includes(selected.status)"
              class="restore"
              :disabled="store.busy"
              @click="store.mutate('/extraction/stop', { path })"
            >
              完成当前样本后停止</button
            ><button
              class="download"
              :disabled="store.busy"
              @click="store.download('batch_log', 'worker.log', path)"
            >
              下载完整任务日志
            </button>
            <TrashAction
              :path="selected.path.slice(0, -'/state.json'.length)"
              scope="batches"
              :disabled="active"
              @changed="refreshBatches"
            />
          </div>
        </template>
      </div>
      <template v-if="selected"
        ><p role="status">{{ label(selected.status) }} · {{ selected.message }}</p>
        <section class="batch-review" aria-label="样本审核">
          <div class="actions">
            <h3>审核纳入样本</h3>
            <label
              >审核排序<select v-model="auditOrder">
                <option value="original">原始顺序</option>
                <option value="failed">失败优先</option>
                <option value="cells">细胞数从少到多</option>
                <option value="features">特征数从少到多</option>
              </select></label
            ><small>成功样本范围 · 细胞 {{ auditRange[0] }} · 特征 {{ auditRange[1] }}</small>
          </div>
          <p class="muted">先核对信号和 QC。点击「建立当前数据集」纳入已选样本。</p>
          <div class="actions batch-review-selection">
            <p>已选择 {{ included.length }} / {{ counts.success }} 个成功样本</p>
            <button :disabled="store.busy || active" @click="selectAllSuccesses">
              全选成功样本
            </button>
            <button :disabled="store.busy || active || !included.length" @click="clearSelection">
              清空选择
            </button>
            <div class="actions batch-review-actions">
              <button
                class="preview"
                :disabled="
                  store.busy || !included.length || ['queued', 'running'].includes(selected.status)
                "
                @click="review(true)"
              >
                比较所选成功样本的 QC</button
              ><button
                class="primary"
                :disabled="
                  store.busy || !included.length || ['queued', 'running'].includes(selected.status)
                "
                @click="review()"
              >
                建立当前数据集
              </button>
            </div>
          </div>
          <div v-if="reviewBuilt && store.project.dataset" class="state-note actions" role="status">
            <span
              >当前数据集已建立（{{ store.project.dataset.cells }} 细胞 ×
              {{ store.project.dataset.features }} 特征）。</span
            >
            <RouterLink to="/annotation" class="button">前往特征注释 →</RouterLink>
            <RouterLink to="/data-check" class="button primary">进入数据检查 →</RouterLink>
          </div>
          <p v-if="reviewPhase" role="status">{{ reviewPhase }}</p>
          <div class="table-scroll batch-sample-table">
            <table>
              <thead>
                <tr>
                  <th scope="col" class="batch-include">纳入</th>
                  <th scope="col">样本</th>
                  <th scope="col">状态</th>
                  <th scope="col" class="batch-count">细胞</th>
                  <th scope="col" class="batch-count">特征</th>
                  <th scope="col">错误</th>
                  <th scope="col">信号</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="s in auditRows" :key="s.id">
                  <td class="batch-include">
                    <input
                      v-if="s.status === 'succeeded'"
                      v-model="included"
                      :aria-label="`${s.name} · ${s.cells} 细胞`"
                      type="checkbox"
                      :value="s.id"
                      :disabled="store.busy || ['queued', 'running'].includes(selected.status)"
                      @change="rememberSelection"
                    />
                    <span v-else aria-hidden="true">—</span>
                  </td>
                  <td>
                    {{ s.name }}
                    <details v-if="s.effective_parameters">
                      <summary>
                        {{ s.parameter_source === 'sample' ? '样本例外' : '项目默认' }} · 运行值
                      </summary>
                      <div v-for="(v, k) in s.effective_parameters" :key="k">
                        {{ displayName(String(k)) }} · {{ v ?? '—' }}
                      </div>
                      <span v-if="s.started_at && s.finished_at"
                        >耗时
                        {{
                          ((Date.parse(s.finished_at) - Date.parse(s.started_at)) / 1000).toFixed(1)
                        }}
                        秒</span
                      >
                    </details>
                  </td>
                  <td>
                    <span class="batch-row-state" :data-status="s.status">{{
                      label(s.status)
                    }}</span>
                  </td>
                  <td class="batch-count">{{ s.cells ?? '—' }}</td>
                  <td class="batch-count">{{ s.features ?? '—' }}</td>
                  <td>{{ s.error || '—' }}</td>
                  <td>
                    <button
                      class="preview"
                      :disabled="store.busy || s.status !== 'succeeded'"
                      :aria-expanded="signalSample === s.id"
                      @click="showSignal(s.id)"
                    >
                      {{ signalSample === s.id ? '收起信号' : '查看信号' }}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="signalSample" class="card review-signal-panel">
            <div class="actions">
              <strong>样本信号 · {{ sampleNames[signalSample] || signalSample }}</strong>
              <label
                >批次信号<select
                  v-model="signalTic"
                  :disabled="store.busy || signalLoading"
                  @change="loadSignal"
                >
                  <option :value="false">参考离子 EIC</option>
                  <option :value="true">已保存的 MS1 TIC</option>
                </select></label
              >
              <button @click="signalSample = ''">收起信号</button>
            </div>
            <p v-if="signalLoading" role="status">正在读取信号…</p>
            <p v-if="signalError" role="alert">
              {{ signalError }} <button class="preview" @click="loadSignal">重试</button>
            </p>
            <CellWindowPlot v-if="signalFigure" :figure="signalFigure" name="extraction-signal" />
          </div>
          <BatchSpectrum
            v-if="!['queued', 'running'].includes(selected.status)"
            :key="selected.path"
            :batch="selected"
          />
          <div v-if="figures.length" class="qc-figures">
            <PlotView
              v-for="(figure, i) in figures"
              :key="i"
              :figure="figure"
              :name="`batch-qc-${i}`"
            />
          </div>
        </section>
      </template>

      <p v-else class="muted">尚无处理批次。可先前往原始谱页面检查信号与参数。</p>
    </div>
    <BatchComparison :batches="batchList" :selected="path" />
  </section>
  <div v-else class="card empty-state">
    <h1>请先打开项目</h1>
    <RouterLink to="/projects">前往项目首页 →</RouterLink>
  </div>
</template>
<style scoped>
.batch-task-panel > .section-heading {
  margin-bottom: 8px;
}
.batch-task-panel > .section-heading h2,
.batch-review > h3 {
  margin: 0;
}
.batch-task-panel > p {
  margin: 8px 0;
}
.batch-review {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}
.batch-review > .muted {
  margin: 4px 0 8px;
}
.batch-review-selection,
.batch-review-actions {
  margin: 10px 0;
}
.batch-review-selection p {
  margin: 0 4px 0 0;
  font-variant-numeric: tabular-nums;
}
.batch-review-actions {
  margin-left: auto;
  margin-top: 0;
  margin-bottom: 0;
}
.batch-sample-table {
  max-height: 410px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: var(--control-radius);
}
.review-signal-panel {
  margin: 12px 0;
}
.qc-figures {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 12px;
}
.batch-sample-table th {
  position: sticky;
  top: 0;
  z-index: 1;
}
.batch-include {
  width: 50px;
  text-align: center;
}
.batch-include input {
  display: block;
  margin: 0 auto;
}
.batch-count {
  text-align: right;
  min-width: 70px;
}
.batch-row-state[data-status='succeeded'] {
  color: #17684a;
  font-weight: 650;
}
.batch-row-state[data-status='failed'],
.batch-row-state[data-status='interrupted'] {
  color: #a62d3e;
  font-weight: 650;
}
.extraction-preparation > summary {
  color: #284b55;
  font-size: 16px;
  font-weight: 600;
}
</style>
