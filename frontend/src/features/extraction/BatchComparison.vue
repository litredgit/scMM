<script setup lang="ts">
import { formatTime } from '../../help/time'
import { computed, ref, shallowRef, watch } from 'vue'
import { useWorkspace } from '../../stores/workspace'
import { useWorkspaceReads } from '../../api/workspaceReads'
import { useViewState } from '../../api/viewState'
import { openCsvText } from '../../api/csvExport'
import { displayName } from '../../help/labels'
import PlotView from '../../components/PlotView.vue'
import CellWindowPlot from '../spectra/CellWindowPlot.vue'
import DataTableView from '../../components/DataTable.vue'
import type { Batch, Figure } from '../../api/types'
const props = defineProps<{ batches: Batch[]; selected: string }>()
const store = useWorkspace()
const a = ref(''),
  b = ref(''),
  sample = ref('')
const compareTab = ref<'summary' | 'qc' | 'signals'>('summary')
const differencesOnly = ref(true),
  linked = ref(true)
const linkedViewport = ref<Record<string, unknown>>({})
const signalA = shallowRef<Figure>(),
  signalB = shallowRef<Figure>()
type Comparison = {
  batch_A: string
  batch_B: string
  parameters: { scope: string; parameter: string; A: unknown; B: unknown; changed: boolean }[]
  samples: {
    sample_id: string
    name_A: string
    name_B: string
    input: string
    status_A: string
    status_B: string
    cells_A: number
    cells_B: number
    features_A: number
    features_B: number
    cell_difference: number | null
  }[]
  figures: Figure[]
  warnings: string[]
  export_tables: Record<string, string>
}
const result = shallowRef<Comparison>()
const reads = useWorkspaceReads(() => [
  store.current?.workspace_id,
  store.project?.path,
  a.value,
  b.value,
])
const signals = useWorkspaceReads(() => [
  store.current?.workspace_id,
  store.project?.path,
  a.value,
  b.value,
  sample.value,
])
const ended = computed(() =>
  props.batches.filter((batch) => !['queued', 'running'].includes(batch.status)),
)
watch(
  () => ended.value.map((batch) => batch.path).join('|'),
  () => {
    if (!ended.value.some((batch) => batch.path === a.value))
      a.value =
        ended.value.find((batch) => batch.path === props.selected)?.path ??
        ended.value[0]?.path ??
        ''
    if (!ended.value.some((batch) => batch.path === b.value) || b.value === a.value)
      b.value = ended.value.find((batch) => batch.path !== a.value)?.path ?? ''
  },
  { immediate: true },
)
watch([a, b], () => {
  result.value = undefined
  sample.value = ''
  signalA.value = undefined
  signalB.value = undefined
  linkedViewport.value = {}
})
watch(sample, () => {
  signalA.value = undefined
  signalB.value = undefined
  linkedViewport.value = {}
})
const inputs: Record<string, string> = {
  same: '相同输入身份',
  changed: '输入身份不同',
  unknown: '输入身份无法核实',
  only_A: '仅 A 有此样本',
  only_B: '仅 B 有此样本',
}
const parameterTable = computed(() => {
  const rows = (result.value?.parameters ?? [])
    .filter((row) => !differencesOnly.value || row.changed)
    .map((row) => ({
      ...row,
      scope:
        row.scope === 'project'
          ? '项目默认'
          : (result.value?.samples.find((sample) => sample.sample_id === row.scope)?.name_A ??
            result.value?.samples.find((sample) => sample.sample_id === row.scope)?.name_B ??
            row.scope),
      parameter: displayName(row.parameter),
      changed: row.changed ? '不同' : '相同',
      A: JSON.stringify(row.A) ?? '—',
      B: JSON.stringify(row.B) ?? '—',
    }))
  return { columns: ['scope', 'parameter', 'A', 'B', 'changed'], rows, total: rows.length }
})
const sampleTable = computed(() => ({
  columns: [
    'name_A',
    'name_B',
    'input',
    'status_A',
    'status_B',
    'cells_A',
    'cells_B',
    'cell_difference',
    'features_A',
    'features_B',
  ],
  rows: (result.value?.samples ?? []).map((row) => ({
    ...row,
    input: inputs[row.input] ?? row.input,
    status_A: status(row.status_A),
    status_B: status(row.status_B),
  })),
  total: result.value?.samples.length ?? 0,
}))
function status(value: string) {
  return (
    (
      {
        succeeded: '成功',
        failed: '失败',
        missing: '无记录',
        skipped: '跳过',
        waiting: '未处理',
      } as Record<string, string>
    )[value] ?? value
  )
}
const detailsTable = computed(() => ({
  columns: ['sample_id', 'path_A', 'path_B', 'error_A', 'error_B'],
  rows: result.value?.samples ?? [],
  total: result.value?.samples.length ?? 0,
}))
const common = computed(
  () =>
    result.value?.samples.filter(
      (row) => row.status_A === 'succeeded' && row.status_B === 'succeeded',
    ) ?? [],
)
const { error: compareError, loading: comparing } = reads
const { error: signalError, loading: signalLoading } = signals
async function compare() {
  const value = await reads.run((read) =>
    read<Comparison>('/extraction/compare', { path_a: a.value, path_b: b.value }),
  )
  if (value) {
    result.value = value
    signalA.value = undefined
    signalB.value = undefined
    sample.value = common.value[0]?.sample_id ?? ''
  }
}
async function signal() {
  const sampleId = sample.value
  const values = await signals.run((read) =>
    Promise.all(
      [a.value, b.value].map((path) =>
        read<{ value: { figure: Figure } }>('/extraction/signal', { path, sample_id: sampleId }),
      ),
    ),
  )
  if (values) {
    signalA.value = values[0]?.value.figure
    signalB.value = values[1]?.value.figure
  }
}
function sync(viewport: Record<string, unknown>) {
  if (linked.value)
    linkedViewport.value = Object.fromEntries(
      Object.entries(viewport).filter(([key]) => /^xaxis\d*\./.test(key)),
    )
}
function download(name: string) {
  const source = result.value
  const table = source?.export_tables[name]
  if (table !== undefined)
    openCsvText(`batch-comparison-${name}.csv`, table, () => result.value === source)
}
useViewState('batch-comparison', { a, b, differencesOnly, linked })
</script>
<template>
  <details class="card batch-comparison">
    <summary>比较两个处理批次</summary>
    <p>
      读取已有结果，按稳定样本 ID
      对照；比较不重新提取、不建立或替换当前数据。特征轴可能不同，数量增加不代表质量提高。
    </p>
    <div class="field-grid">
      <label
        >批次 A<select v-model="a" aria-label="对比批次 A" :disabled="store.busy">
          <option value="">请选择</option>
          <option
            v-for="batch in ended"
            :key="batch.path"
            :value="batch.path"
            :disabled="batch.path === b"
          >
            {{ formatTime(batch.created_at) }} · {{ batch.path.split('/').at(-2) }}
          </option>
        </select></label
      >
      <label
        >批次 B<select v-model="b" aria-label="对比批次 B" :disabled="store.busy">
          <option value="">请选择</option>
          <option
            v-for="batch in ended"
            :key="batch.path"
            :value="batch.path"
            :disabled="batch.path === a"
          >
            {{ formatTime(batch.created_at) }} · {{ batch.path.split('/').at(-2) }}
          </option>
        </select></label
      >
    </div>
    <div class="actions">
      <button
        class="preview"
        :disabled="comparing || !a || !b || a === b"
        :title="!a || !b ? '请选择两个不同的已结束批次' : a === b ? '批次 A 与 B 不能相同' : ''"
        @click="compare"
      >
        比较两个批次
      </button>
      <span v-if="ended.length < 2" class="muted">需要两个已结束的批次。</span>
    </div>
    <p v-if="compareError" role="alert">{{ compareError }}</p>
    <template v-if="result">
      <p v-for="warning in result.warnings" :key="warning" class="state-note">{{ warning }}</p>
      <div class="segmented-group" role="tablist" aria-label="批次对比结果维度">
        <button
          role="tab"
          :aria-selected="compareTab === 'summary'"
          :class="{ selected: compareTab === 'summary' }"
          @click="compareTab = 'summary'"
        >
          样本与参数对照
        </button>
        <button
          role="tab"
          :aria-selected="compareTab === 'qc'"
          :class="{ selected: compareTab === 'qc' }"
          @click="compareTab = 'qc'"
        >
          逐样本 QC
        </button>
        <button
          role="tab"
          :aria-selected="compareTab === 'signals'"
          :class="{ selected: compareTab === 'signals' }"
          @click="compareTab = 'signals'"
        >
          同一样本信号
        </button>
      </div>
      <div v-show="compareTab === 'summary'">
        <div class="section-heading">
          <h3>输入与处理结果</h3>
          <button class="download" @click="download('samples')">下载样本结果对比 CSV</button>
        </div>
        <DataTableView :table="sampleTable" />
        <details>
          <summary>输入路径与失败详情</summary>
          <DataTableView :table="detailsTable" />
        </details>
        <div class="section-heading">
          <h3>参数对照</h3>
          <button class="download" @click="download('parameters')">下载参数对比 CSV</button>
        </div>
        <label class="inline-check"
          ><input type="checkbox" v-model="differencesOnly" />只看差异参数</label
        >
        <DataTableView :table="parameterTable" />
      </div>
      <div v-show="compareTab === 'qc'">
        <div class="section-heading">
          <h3>逐样本 QC</h3>
          <button class="download" @click="download('cells')">下载完整细胞 QC 对比 CSV</button>
        </div>
        <div v-if="result.figures.length" class="qc-figures">
          <PlotView
            v-for="(figure, i) in result.figures"
            :key="i"
            :figure="figure"
            :name="`batch-comparison-qc-${i}`"
          />
        </div>
      </div>
      <div v-show="compareTab === 'signals'">
        <h3>同一样本信号</h3>
        <div class="actions">
          <label
            >信号对照样本<select
              v-model="sample"
              aria-label="批次对比信号样本"
              :disabled="store.busy"
            >
              <option value="">请选择</option>
              <option v-for="row in common" :key="row.sample_id" :value="row.sample_id">
                {{ row.name_A }} · {{ inputs[row.input] }}
              </option>
            </select></label
          >
          <button
            class="preview"
            :disabled="signalLoading || !sample"
            :title="!sample ? '请先选择两批共有的成功样本' : ''"
            @click="signal"
          >
            并排查看两批信号
          </button>
          <label class="inline-check"><input type="checkbox" v-model="linked" />联动时间轴</label>
        </div>
        <p v-if="signalError" role="alert">{{ signalError }}</p>
        <div v-if="signalA && signalB" class="comparison-signals">
          <section>
            <h4>批次 A</h4>
            <CellWindowPlot
              :figure="signalA"
              name="batch-comparison-signal-A"
              :linked-viewport="linked ? linkedViewport : undefined"
              @viewport="sync"
            />
          </section>
          <section>
            <h4>批次 B</h4>
            <CellWindowPlot
              :figure="signalB"
              name="batch-comparison-signal-B"
              :linked-viewport="linked ? linkedViewport : undefined"
              @viewport="sync"
            />
          </section>
        </div>
      </div>
    </template>
  </details>
</template>
<style scoped>
.qc-figures {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
</style>
