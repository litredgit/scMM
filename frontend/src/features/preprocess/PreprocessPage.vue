<script setup lang="ts">
import ObservationValues from '../../components/ObservationValues.vue'
import MethodPanel from '../methods/MethodPanel.vue'
import ScientificInput from '../../components/ScientificInput.vue'
import { useRoute } from 'vue-router'
import SelectionLabels from './SelectionLabels.vue'
import MatrixDownload from '../../components/MatrixDownload.vue'
import { useViewState } from '../../api/viewState'
import { useReadScope } from '../../api/readScope'
import { displayName } from '../../help/labels'
import { ref, computed, watch, nextTick } from 'vue'
import { normalizationHelp } from '../../help/fields'
import { useWorkspace } from '../../stores/workspace'
import type { QC, AnalysisInfo, DataTable } from '../../api/types'
import PlotView from '../../components/PlotView.vue'
import DataTableView from '../../components/DataTable.vue'
import QCComparison from './QCComparison.vue'
import QualityPanel from './QualityPanel.vue'
import BatchCorrectionForm from './BatchCorrectionForm.vue'
import DataViewSelector from '../ions/DataViewSelector.vue'
const store = useWorkspace()
function spaceName(space?: string) {
  const names: Record<string, string> = {
    linear_abundance: '线性丰度',
    log_abundance: '对数丰度',
    standard_score: '标准分',
    other: '其他变换',
    unknown: '数值空间未声明',
  }
  return names[space ?? 'unknown']
}
const stages = [
  { key: 'remove_outliers', name: '异常值处理', group: 'core', order: 1 },
  { key: 'filter', name: '筛选', group: 'core', order: 2 },
  { key: 'impute', name: '零值插补', group: 'core', order: 3 },
  { key: 'normalize', name: '归一化', group: 'core', order: 4 },
  { key: 'transform', name: '数值变换', group: 'core', order: 5 },
  { key: 'standardize', name: '标准化', group: 'core', order: 6 },
  { key: 'batch_correction', name: '批次校正', group: 'extra', order: 0 },
  { key: 'subset', name: '按稳定 ID 取子集', group: 'extra', order: 0 },
  { key: 'gate', name: '细胞圈门', group: 'extra', order: 0 },
  { key: 'qc', name: 'QC 检查', group: 'extra', order: 0 },
]
const completedOps = computed(() => {
  const ops = new Set<string>()
  const snapshots = new Map<string, string[]>()
  const transforms = ['normalize', 'standardize', 'transform', 'impute', 'batch_correction']
  for (const row of info.value?.history ?? []) {
    const op = String((row as Record<string, unknown>).operation ?? '')
    const params = (row as Record<string, unknown>).parameters as
      Record<string, unknown> | undefined
    if (op === 'restore') {
      transforms.forEach((k) => ops.delete(k))
      for (const k of snapshots.get(String(params?.layer)) ?? []) ops.add(k)
    } else if (op === 'outliers') ops.add('remove_outliers')
    else if (op === 'normalize' && params?.method) {
      const m = String(params.method)
      if (m === 'log') ops.add('transform')
      else if (standardizationMethods.includes(m)) ops.add('standardize')
      else ops.add('normalize')
    } else if (op) {
      ops.add(op)
    }
    if (row.layer)
      snapshots.set(
        String(row.layer),
        [...ops].filter((k) => transforms.includes(k)),
      )
  }
  return ops
})
const historyOpen = ref(false)
const historyPanel = ref<HTMLElement>()
async function showHistory() {
  historyOpen.value = true
  await nextTick()
  historyPanel.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
const qc = ref<QC>(),
  info = ref<AnalysisInfo>(),
  impact = ref<{ impact: { object: string; before: number; after: number }[]; qc: QC }>()
const operation = ref('remove_outliers'),
  imputation = ref('median'),
  minTotal = ref(0),
  minDetected = ref(0.2),
  fraction = ref(0.2),
  contamination = ref(0.05),
  layer = ref('')
const normalizationMethods = ['total', 'max', 'pqn', 'quantile']
const standardizationMethods = ['zscore', 'minmax']
const normalizeMethod = ref('total')
const standardizeMethod = ref('zscore')
const correction = ref({
  method: 'linear',
  batch_key: '',
  layer: '',
  covariates: [] as string[],
  reference: '',
  scale: false,
})
const correctionReady = computed(
  () =>
    operation.value !== 'batch_correction' ||
    ((info.value?.observations[correction.value.batch_key]?.filter(Boolean).length ?? 0) >= 2 &&
      (correction.value.method === 'location_scale' || correction.value.covariates.length <= 20)),
)
watch(
  () => correction.value.batch_key,
  () => {
    correction.value.reference = ''
    correction.value.covariates = correction.value.covariates.filter(
      (key) => key !== correction.value.batch_key,
    )
  },
)
watch(
  () => [info.value?.token[0], info.value?.token[1]],
  () => {
    const layers = info.value?.layers ?? []
    const obs = info.value?.observations ?? {}
    if (correction.value.layer && !layers.includes(correction.value.layer))
      correction.value.layer = ''
    if (correction.value.batch_key && !(correction.value.batch_key in obs))
      correction.value.batch_key = ''
    if (
      correction.value.reference &&
      !(obs[correction.value.batch_key] ?? []).includes(correction.value.reference)
    )
      correction.value.reference = ''
    correction.value.covariates = correction.value.covariates.filter(
      (key) => key in obs && key !== correction.value.batch_key,
    )
  },
)
const matrixTransform = computed(() =>
  ['normalize', 'standardize', 'transform'].includes(operation.value),
)
const method = computed({
  get: () =>
    operation.value === 'transform'
      ? 'log'
      : operation.value === 'standardize'
        ? standardizeMethod.value
        : normalizeMethod.value,
  set: (value: string) => {
    if (standardizationMethods.includes(value)) {
      standardizeMethod.value = value
      if (operation.value === 'normalize') operation.value = 'standardize'
    } else if (normalizationMethods.includes(value)) {
      normalizeMethod.value = value
    } else if (value === 'log' && operation.value === 'normalize') {
      operation.value = 'transform'
    }
  },
})
const hasAdvanced = computed(
  () =>
    operation.value === 'remove_outliers' ||
    (operation.value === 'impute' && imputation.value === 'knn') ||
    (matrixTransform.value && ['total', 'max', 'zscore', 'minmax', 'pqn'].includes(method.value)),
)

const availableMethods = computed(() =>
  operation.value === 'transform'
    ? ['log']
    : operation.value === 'standardize'
      ? standardizationMethods
      : normalizationMethods,
)
const advanced = ref({
  scale: 1,
  axis: null as number | null,
  reference: 'median',
  n_neighbors: 5,
  weights: 'uniform',
  n_estimators: 100,
  random_state: 42,
  max_samples: 'auto',
  max_features: '1.0',
  bootstrap: false,
})
const subsetCells = ref(''),
  subsetFeatures = ref('')
const stage = computed(() => stages.find((item) => item.key === operation.value) ?? stages[0]!)
function ids(value: string) {
  const result = value
    .split(/[\n,;]+/)
    .map((v) => v.trim())
    .filter(Boolean)
  return result.length ? result : null
}
const route = useRoute()
watch(
  () => route.query.step,
  (step) => {
    if (typeof step === 'string' && stages.some((item) => item.key === step)) operation.value = step
  },
  { immediate: true },
)
const signature = computed(() =>
  JSON.stringify([
    operation.value,
    method.value,
    imputation.value,
    minTotal.value,
    minDetected.value,
    fraction.value,
    contamination.value,
    layer.value,
    advanced.value,
    subsetCells.value,
    subsetFeatures.value,
    correction.value,
  ]),
)
watch(signature, () => (impact.value = undefined))
const reads = useReadScope(
  () => [
    store.current?.workspace_id,
    store.project?.path,
    store.project?.dataset?.id,
    store.project?.dataset?.revision,
  ],
  () => void refresh(),
)
let generation = 0
async function refresh() {
  const token = ++generation
  const ticket = reads.begin()
  const accept = () => ticket() && token === generation
  if (!accept()) return
  qc.value = undefined
  info.value = undefined
  impact.value = undefined
  if (!store.project?.dataset?.cells || store.project.dataset.quantitation_available === false)
    return
  const values = await Promise.all([
    store.read<QC>('/analysis/qc', undefined, accept),
    store.read<AnalysisInfo>('/analysis', undefined, accept),
  ])
  if (!accept()) return
  qc.value = values[0]
  info.value = values[1]
  layer.value = info.value?.layers[0] ?? ''
}
watch(
  [
    () => store.project?.path,
    () => store.project?.dataset?.id,
    () => store.project?.dataset?.revision,
  ],
  () => void refresh(),
  { immediate: true },
)
function options() {
  if (operation.value === 'batch_correction') {
    const { method, batch_key, layer, covariates, reference, scale } = correction.value
    return {
      method,
      batch_key,
      layer: layer || null,
      covariates: method === 'location_scale' ? [] : covariates,
      reference: method === 'location_scale' ? reference || null : null,
      scale: method === 'location_scale' && scale,
    }
  }
  if (operation.value === 'subset')
    return { cell_ids: ids(subsetCells.value), feature_ids: ids(subsetFeatures.value) }
  return operation.value === 'filter'
    ? {
        min_total: minTotal.value,
        min_detected: minDetected.value,
        min_feature_fraction: fraction.value,
      }
    : matrixTransform.value
      ? {
          method: method.value,
          scale: advanced.value.scale,
          axis: advanced.value.axis,
          reference: advanced.value.reference,
        }
      : operation.value === 'impute'
        ? {
            method: imputation.value,
            n_neighbors: advanced.value.n_neighbors,
            weights: advanced.value.weights,
          }
        : {
            contamination: contamination.value,
            random_state: advanced.value.random_state,
            n_estimators: advanced.value.n_estimators,
            max_samples: advanced.value.max_samples,
            max_features: advanced.value.max_features,
            bootstrap: advanced.value.bootstrap,
          }
}
async function run(preview: boolean) {
  const kind = matrixTransform.value ? 'normalize' : operation.value
  if (preview)
    impact.value = await store.command('/analysis/operation', {
      operation: kind,
      options: options(),
      preview: true,
    })
  else {
    const applied = await store.mutate(
      '/analysis/operation',
      { operation: kind, options: options(), preview: false },
      'POST',
      '预处理已应用，下游分析结果已失效。',
    )
    if (applied)
      operation.value =
        operation.value === 'remove_outliers'
          ? 'filter'
          : operation.value === 'filter' || operation.value === 'impute'
            ? 'normalize'
            : operation.value
  }
}
const history = computed<DataTable>(() => ({
  columns: ['operation', 'parameters', 'layer', 'revision', 'shape', 'at'],
  rows: info.value?.history ?? [],
  total: info.value?.history.length ?? 0,
}))
const countTables = computed(() => {
  const rows = (impact.value?.impact ?? []).map((row) => ({
    ...row,
    change: row.after - row.before,
  }))
  return {
    totals: {
      columns: ['指标', '操作前', '候选后', '变化'],
      rows: rows
        .slice(0, 2)
        .map((r) => ({ 指标: r.object, 操作前: r.before, 候选后: r.after, 变化: r.change })),
      total: 2,
    },
    samples: {
      columns: ['样本', '操作前细胞数', '候选后细胞数', '细胞数变化'],
      rows: rows.slice(2).map((r) => ({
        样本: r.object,
        操作前细胞数: r.before,
        候选后细胞数: r.after,
        细胞数变化: r.change,
      })),
      total: Math.max(0, rows.length - 2),
    },
  }
})
useViewState('preprocess', {
  operation,
  method,
  normalizeMethod,
  standardizeMethod,
  imputation,
  minTotal,
  minDetected,
  fraction,
  contamination,
  layer,
  advanced,
  subsetCells,
  subsetFeatures,
  correction,
})
</script>
<template>
  <section
    v-if="store.project?.dataset?.cells && store.project.dataset.quantitation_available !== false"
    class="preprocess-page"
  >
    <div class="page-title">
      <h1>预处理</h1>
      <small
        >{{ store.project.dataset.cells }}
        {{ store.project.dataset.observation_kind === 'sample' ? '样本' : '细胞' }} ×
        {{ store.project.dataset.features }} 特征 · {{ spaceName(info?.value_space) }} · ✓
        当前生效</small
      >
      <div class="actions">
        <button class="restore" @click="showHistory">历史与恢复</button>
      </div>
    </div>
    <DataViewSelector />
    <ObservationValues
      v-if="info"
      :info="info"
      @append="
        (key, values) => {
          if (info) info.observations[key] = values
        }
      "
    />
    <MethodPanel kind="preprocessing" :info="info" @completed="refresh" />
    <section class="card preprocess-toolbar">
      <div class="actions preprocess-stages" role="group" aria-label="预处理操作">
        <span class="preprocess-group-label">推荐流程</span>
        <button
          v-for="step in stages.filter((s) => s.group === 'core')"
          :key="step.key"
          :aria-pressed="operation === step.key"
          :disabled="store.busy"
          @click="operation = step.key"
        >
          {{ step.name
          }}<span v-if="completedOps.has(step.key)" class="preprocess-done" aria-hidden="true">
            ✓</span
          >
        </button>
        <span class="preprocess-group-label">扩展</span>
        <button
          v-for="step in stages.filter((s) => s.group === 'extra')"
          :key="step.key"
          :aria-pressed="operation === step.key"
          :disabled="store.busy"
          @click="operation = step.key"
        >
          {{ step.name
          }}<span v-if="completedOps.has(step.key)" class="preprocess-done" aria-hidden="true">
            ✓</span
          >
        </button>
      </div>
      <MatrixDownload source="current" embedded compact />
    </section>
    <QualityPanel v-show="operation === 'qc'" :info="info" />
    <div v-if="operation !== 'gate' && operation !== 'qc'" class="preprocess-workspace">
      <div class="card preprocess-parameters">
        <h2>{{ stage.name }}</h2>
        <p v-if="operation === 'impute'" class="muted">默认跳过插补，可根据数据和分析需求选用。</p>
        <div class="field-grid">
          <BatchCorrectionForm
            v-if="operation === 'batch_correction'"
            v-model="correction"
            :busy="store.busy"
            :info="info"
          />
          <template v-if="operation === 'filter'"
            ><label
              ><FieldLabel name="min_total" /><ScientificInput
                aria-label="min_total"
                :model-value="minTotal"
                @update:model-value="minTotal = $event ?? 0"
                scientific
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="min_detected" /><input
                aria-label="min_detected"
                v-model.number="minDetected"
                type="number"
                min="0"
                max="1"
                step="0.01"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="min_feature_fraction" /><input
                aria-label="min_feature_fraction"
                v-model.number="fraction"
                type="number"
                min="0"
                max="1"
                step="any"
                :disabled="store.busy" /></label></template
          ><label v-if="matrixTransform && operation !== 'transform'"
            >{{ operation === 'standardize' ? '标准化方法' : '归一化方法'
            }}<select
              :key="operation"
              aria-label="normalization"
              v-model="method"
              :disabled="store.busy"
            >
              <option :value="v" v-for="v in availableMethods" :key="v">
                {{ displayName(v) }}
              </option>
            </select></label
          ><label v-if="operation === 'impute'"
            ><FieldLabel name="imputation" /><select
              aria-label="imputation"
              v-model="imputation"
              :disabled="store.busy"
            >
              <option value="median">中位数</option>
              <option value="mean">均值</option>
              <option value="knn">近邻插补</option>
              <option value="most_frequent">众数</option>
            </select></label
          ><label v-if="operation === 'remove_outliers'"
            ><FieldLabel name="contamination" /><input
              aria-label="contamination"
              v-model.number="contamination"
              type="number"
              min="0.001"
              max="0.5"
              step="0.01"
              :disabled="store.busy"
          /></label>
        </div>
        <div v-if="operation === 'subset'" class="field-grid">
          <label
            >保留细胞 ID（空白保留全部）<textarea
              aria-label="子集细胞ID"
              v-model="subsetCells"
              rows="4"
              :disabled="store.busy"
            />
          </label>
          <label
            >保留特征 ID（空白保留全部）<textarea
              aria-label="子集特征ID"
              v-model="subsetFeatures"
              rows="4"
              :disabled="store.busy"
            />
          </label>
        </div>
        <details v-show="hasAdvanced" class="preprocessing-advanced">
          <summary>预处理高级参数</summary>
          <div class="field-grid">
            <template v-if="matrixTransform">
              <label v-if="method === 'total'"
                ><span title="scale：归一化后每个细胞的总量，须大于零">总量尺度</span
                ><input
                  aria-label="归一化总量尺度"
                  type="number"
                  min="0"
                  step="any"
                  v-model.number="advanced.scale"
                  :disabled="store.busy"
              /></label>
              <label v-if="['max', 'zscore', 'minmax'].includes(method)"
                ><span title="axis：0 按特征跨细胞，1 按细胞跨特征；自动沿用该方法默认值"
                  >计算方向</span
                ><select aria-label="归一化计算方向" v-model="advanced.axis" :disabled="store.busy">
                  <option :value="null">方法默认</option>
                  <option :value="0">按特征（跨细胞）</option>
                  <option :value="1">按细胞（跨特征）</option>
                </select></label
              >
              <label v-if="method === 'pqn'"
                ><span title="reference：各特征仅用检出值构造参考谱；自定义向量使用 Python API"
                  >参考谱</span
                ><select aria-label="PQN参考谱" v-model="advanced.reference" :disabled="store.busy">
                  <option value="median">中位数</option>
                  <option value="mean">均值</option>
                </select></label
              >
            </template>
            <template v-if="operation === 'impute' && imputation === 'knn'">
              <label
                ><span title="n_neighbors：正整数；实际邻居数不超过细胞数，距离可用供体可能更少"
                  >近邻数</span
                ><input
                  aria-label="插补近邻数"
                  type="number"
                  min="1"
                  step="1"
                  v-model.number="advanced.n_neighbors"
                  :disabled="store.busy"
              /></label>
              <label
                ><span title="weights：uniform 等权，distance 按可用距离倒数加权">近邻权重</span
                ><select
                  aria-label="插补近邻权重"
                  v-model="advanced.weights"
                  :disabled="store.busy"
                >
                  <option value="uniform">等权</option>
                  <option value="distance">距离加权</option>
                </select></label
              >
            </template>
            <template v-if="operation === 'remove_outliers'">
              <label
                ><span title="n_estimators：IsolationForest 树数量，1 至 10000">树数量</span
                ><input
                  aria-label="异常检测树数量"
                  type="number"
                  min="1"
                  max="10000"
                  step="1"
                  v-model.number="advanced.n_estimators"
                  :disabled="store.busy"
              /></label>
              <label
                ><span title="max_samples：auto、整数细胞数或 (0,1] 小数比例，不能超过当前细胞数"
                  >每树细胞数 / 比例</span
                ><input
                  aria-label="异常检测细胞子采样"
                  v-model="advanced.max_samples"
                  :disabled="store.busy"
              /></label>
              <label
                ><span title="max_features：整数特征数或 (0,1] 小数比例，不能超过当前特征数"
                  >每树特征数 / 比例</span
                ><input
                  aria-label="异常检测特征子采样"
                  v-model="advanced.max_features"
                  :disabled="store.busy"
              /></label>
              <label
                ><span title="random_state：随机种子，记录并随保存保留">随机种子</span
                ><input
                  aria-label="异常检测随机种子"
                  type="number"
                  min="0"
                  max="2147483647"
                  step="1"
                  v-model.number="advanced.random_state"
                  :disabled="store.busy"
              /></label>
              <label
                ><input type="checkbox" v-model="advanced.bootstrap" :disabled="store.busy" /><span
                  title="bootstrap：每棵树有放回抽样"
                  >有放回抽样</span
                ></label
              >
            </template>
          </div>
        </details>
        <div v-if="matrixTransform" class="method-help">
          <p>
            <strong>{{ method }}</strong>
            <HelpTip :text="normalizationHelp[method]!" :label="method" />：{{
              normalizationHelp[method]
            }}
          </p>
          <details>
            <summary>查看本步骤方法</summary>
            <dl class="method-list">
              <div v-for="key in availableMethods" :key="key">
                <dt>{{ key }} <HelpTip :text="normalizationHelp[key]!" :label="key" /></dt>
                <dd>{{ normalizationHelp[key] }}</dd>
              </div>
            </dl>
          </details>
        </div>
        <div class="actions">
          <button
            class="preview"
            :disabled="store.busy || !correctionReady"
            :title="!correctionReady ? '请选择批次列或完善参数' : ''"
            @click="run(true)"
          >
            检查影响</button
          ><button
            class="primary"
            :disabled="store.busy || !correctionReady"
            :title="!correctionReady ? '请选择批次列或完善参数' : ''"
            @click="run(false)"
          >
            应用到当前数据
          </button>
        </div>
      </div>
      <div class="card preprocess-comparison">
        <h2>操作前后对比</h2>
        <template v-if="impact">
          <h3>候选数据（尚未应用）</h3>
          <h3>数据规模</h3>
          <DataTableView :table="countTables.totals" />
          <details v-if="countTables.samples.rows.length" class="qc-details">
            <summary>各样本细胞数</summary>
            <DataTableView :table="countTables.samples" />
          </details>
        </template>
        <template v-else>
          <details class="qc-details">
            <summary>当前来源文件 QC 明细</summary>
            <DataTableView v-if="qc" :table="qc.files" qc />
          </details>
        </template>
        <div class="qc-plots" :class="{ comparing: impact }">
          <div v-if="qc">
            <h3>操作前 · 当前数据</h3>
            <PlotView :figure="qc.figure" name="current-qc" />
            <p v-for="note in qc.notes" :key="note" class="page-note">{{ note }}</p>
          </div>
          <div v-if="impact">
            <h3>候选后 · 尚未应用</h3>
            <PlotView :figure="impact.qc.figure" name="candidate-qc" />
            <p v-for="note in impact.qc.notes" :key="note" class="page-note">{{ note }}</p>
          </div>
        </div>
        <template v-if="impact">
          <details class="qc-details" open>
            <summary>来源文件 QC 指标</summary>
            <QCComparison v-if="qc" :before="qc.files" :after="impact.qc.files" /></details
        ></template>
      </div>
    </div>
    <SelectionLabels v-show="operation !== 'qc'" :promoted="operation === 'gate'" />
    <details
      ref="historyPanel"
      class="card history-panel"
      :open="historyOpen"
      @toggle="historyOpen = ($event.target as HTMLDetailsElement).open"
    >
      <summary>历史与恢复</summary>
      <p class="muted">
        历史包含已被恢复替代的操作。恢复数据层保留当前行列，重置起点可找回过滤前的行列。
      </p>
      <p v-for="(bytes, key) in info?.layer_bytes" :key="key">
        {{ displayName(String(key)) }} · 内存 {{ (bytes / 1048576).toFixed(2) }} MiB
      </p>
      <p v-for="(bytes, key) in info?.branch_bytes" :key="key">
        分支 {{ String(key).slice(0, 8) }} · 矩阵及各层
        {{ (bytes / 1048576).toFixed(2) }} MiB（不含起点与模型）
      </p>
      <DataTableView :table="history" />
      <div class="field-grid">
        <label
          ><FieldLabel name="历史层" /><select
            aria-label="历史层"
            v-model="layer"
            :disabled="store.busy"
          >
            <option v-for="v in info?.layers" :key="v" :value="v">{{ displayName(v) }}</option>
          </select></label
        >
      </div>
      <div class="actions">
        <button
          class="restore"
          :disabled="store.busy || !layer"
          @click="store.mutate('/analysis/operation', { operation: 'restore', options: { layer } })"
        >
          恢复所选层</button
        ><button
          class="restore"
          :disabled="store.busy"
          @click="
            store.mutate(
              '/analysis/operation',
              { operation: 'reset', options: {} },
              'POST',
              '已恢复完整预处理起点。',
            )
          "
        >
          恢复到预处理起点
        </button>
      </div>
    </details>
  </section>
  <div v-else class="card empty-state">
    <h1>{{ store.project?.dataset ? '当前输入为独立特征表' : '尚未建立当前数据集' }}</h1>
    <p>预处理需要定量矩阵。原始谱提取后，请审核并纳入样本；外部矩阵可从统计分析板块导入。</p>
    <p>打开含数据快照的完整项目会自动恢复矩阵，无需再从快照目录选择文件导入。</p>
    <RouterLink to="/extraction">前往提取审核 →</RouterLink>
    <RouterLink to="/statistics">前往统计分析数据入口 →</RouterLink>
    <RouterLink v-if="store.project?.dataset" to="/annotation">继续特征注释 →</RouterLink>
  </div>
</template>

<style scoped>
.preprocess-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 9px 12px;
}
.preprocess-toolbar > .actions {
  gap: 5px;
  margin: 0;
}
.preprocess-stages button[aria-pressed='true'] {
  border-color: #91beb8;
  background: #e8f5f2;
  color: var(--teal);
  font-weight: 650;
}
.preprocess-group-label {
  color: var(--muted);
  font-size: var(--text-small);
  font-weight: 600;
  margin: 0 2px;
}
.preprocess-done {
  color: #176647;
  font-weight: 700;
}
.preprocess-toolbar :deep(.matrix-download) {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin: 0;
}
.preprocess-toolbar :deep(.matrix-download > p) {
  margin: 0;
  font-size: 12px;
}
.preprocess-workspace {
  display: grid;
  gap: 16px;
  align-items: start;
  margin-bottom: 16px;
}
.preprocess-workspace > .card {
  margin: 0;
  min-width: 0;
}
.preprocess-parameters > h2,
.preprocess-comparison > h2 {
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  color: #284b55;
  font-size: 17px;
}
.preprocess-parameters > .muted,
.preprocess-parameters .preprocessing-advanced > p {
  font-size: 12px;
}
.preprocess-comparison {
  container-type: inline-size;
}
.preprocess-comparison :deep(th),
.preprocess-comparison :deep(td) {
  text-align: center;
}
.preprocess-comparison :deep(th .field-label) {
  justify-content: center;
}
.qc-plots {
  display: grid;
  gap: 16px;
}
.qc-plots.comparing {
  grid-template-columns: minmax(0, 1fr);
}
.qc-plots > div {
  min-width: 0;
}
@container (min-width: 900px) {
  .qc-plots.comparing {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}
@media (min-width: 1440px) {
  .preprocess-workspace {
    grid-template-columns: minmax(300px, 330px) minmax(0, 1fr);
  }
  .preprocess-parameters > .field-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
