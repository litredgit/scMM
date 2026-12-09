<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useWorkspace } from '../../stores/workspace'
import { useWorkspaceReads } from '../../api/workspaceReads'
import CellSpectrum from '../spectra/CellSpectrum.vue'
import CellWindowPlot from '../spectra/CellWindowPlot.vue'
import type { Figure } from '../../api/types'

type Cell = {
  id: string
  sample: string
  time: number | null
  intensity: number | null
  raw: boolean
  window?: { path: string; sample_id: string; scan: number }
}
type Distribution = {
  source_identity: string
  layer: string
  state: string
  total: number
  missing: number
  detected: number | null
  detection_rate: number | null
  zeros: number
  mean: number | null
  quartiles: (number | null)[]
  has_time: boolean
  rows: Cell[]
}
const props = defineProps<{
  source: string
  identity: string
  feature: string
  related: { id: string; text: string; mz: number }[]
  samples: string[]
  sample: string
}>()
const store = useWorkspace()
const feature = ref(props.feature)
const sample = ref(props.sample)
const order = ref('intensity')
const offset = ref(0)
const result = shallowRef<Distribution>()
const cell = ref<Cell>()
const key = () => [
  store.project?.path,
  store.current?.workspace_id,
  store.current?.revision,
  props.identity,
  feature.value,
  sample.value,
  order.value,
  offset.value,
]
const reads = useWorkspaceReads(key, () => void load())
const { loading, error } = reads
async function load() {
  result.value = undefined
  cell.value = undefined
  if (!feature.value) return
  const value = await reads.run((read) =>
    read<Distribution>('/lipids/spectrum/cells', {
      source: props.source,
      feature_id: feature.value,
      sample: sample.value,
      order: order.value,
      offset: offset.value,
    }),
  )
  if (value?.source_identity === props.identity) result.value = value
}
watch(
  () => props.feature,
  (value) => {
    feature.value = value
  },
)
watch(
  () => props.sample,
  (value) => {
    sample.value = value
  },
)
watch([feature, sample, order], () => {
  offset.value = 0
})
watch(() => JSON.stringify(key()), load, { immediate: true })
const target = computed(() => ({
  measurement: props.source,
  cells: [cell.value?.id],
  layer: result.value?.layer,
}))
const cellSignal = shallowRef<{ path: string; sample_id: string; figure: Figure }>()
const windowKey = computed(() =>
  cell.value?.window ? [cell.value.window.path, cell.value.window.sample_id].join('|') : '',
)
const signalReads = useWorkspaceReads(
  () => windowKey.value,
  () => {
    if (windowKey.value && !cellSignal.value) void loadSignal()
  },
)
const { error: signalError } = signalReads
async function loadSignal() {
  cellSignal.value = undefined
  const window = cell.value?.window
  if (!window) return
  const result = await signalReads.run((read) =>
    read<{ value: { figure: Figure } }>('/extraction/signal', {
      path: window.path,
      sample_id: window.sample_id,
    }),
  )
  if (result) cellSignal.value = { ...window, figure: result.value.figure }
}
watch(windowKey, loadSignal)
const focusMz = computed(() => props.related.find((item) => item.id === feature.value)?.mz)
const number = (n?: number | null) =>
  n == null ? '—' : n.toLocaleString('en', { maximumSignificantDigits: 5 })
</script>

<template>
  <section class="card" aria-label="细胞强度分布">
    <div class="actions">
      <label class="inline-field"
        >特征
        <select v-model="feature" aria-label="细胞分布特征">
          <option v-for="item in related" :key="item.id" :value="item.id">{{ item.text }}</option>
        </select>
      </label>
      <label class="inline-field"
        >样本
        <select v-model="sample" aria-label="细胞分布样本">
          <option value="">全部样本</option>
          <option v-for="value in samples" :key="value">{{ value }}</option>
        </select>
      </label>
      <label class="inline-field"
        >细胞排序
        <select v-model="order" aria-label="细胞排序">
          <option value="intensity">强度降序</option>
          <option value="time">样本内采集时间升序</option>
        </select>
      </label>
    </div>
    <p v-if="loading" role="status">正在读取细胞分布…</p>
    <p v-if="error" role="alert">
      {{ error }} <button class="preview" @click="load">重试读取分布</button>
    </p>
    <template v-if="result">
      <p>
        {{ result.layer }} · {{ result.state === 'raw' ? '原始强度' : '矩阵值' }} ·
        {{ result.total }} 个细胞 · 零值 {{ result.zeros }} · 缺失 {{ result.missing }}
        <template v-if="result.detected !== null">
          · 检出 {{ result.detected }}（{{
            result.detection_rate === null ? '—' : number(result.detection_rate * 100) + '%'
          }}）</template
        >
      </p>
      <p>
        均值 {{ number(result.mean) }} · Q1 {{ number(result.quartiles[0]) }} · 中位数
        {{ number(result.quartiles[1]) }} · Q3 {{ number(result.quartiles[2]) }}
      </p>
      <p v-if="order === 'time' && !result.has_time" class="muted">当前范围没有采集时间。</p>
      <div class="cell-review-grid">
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>细胞</th>
                <th>样本</th>
                <th>RT (min)</th>
                <th>强度</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in result.rows" :key="row.id">
                <td>
                  <button
                    class="text-button"
                    :aria-pressed="cell?.id === row.id"
                    @click="cell = cell?.id === row.id ? undefined : row"
                  >
                    {{ row.id }}
                  </button>
                </td>
                <td>{{ row.sample }}</td>
                <td>{{ row.time === null ? '—' : (row.time / 60).toFixed(3) }}</td>
                <td>{{ number(row.intensity) }}</td>
              </tr>
            </tbody>
          </table>
          <div class="actions">
            <button :disabled="offset === 0" @click="offset -= 50">上一页</button>
            <button :disabled="offset + 50 >= result.total" @click="offset += 50">下一页</button>
          </div>
        </div>
        <div class="feature-cell-plots">
          <p v-if="cell?.window && !cellSignal && !signalError" role="status">正在读取细胞色谱…</p>
          <p v-if="cell?.window && signalError" role="alert">
            {{ signalError }} <button class="preview" @click="loadSignal">重试读取色谱</button>
          </p>
          <CellWindowPlot
            v-if="cellSignal && cell?.window"
            :figure="cellSignal.figure"
            name="annotation-cell-window"
            :initial-scan="cell.window.scan"
            :initial-target="target"
            :focus-mz="focusMz"
          />
          <CellSpectrum
            v-else-if="cell && (!cell.window || signalError)"
            :target="target"
            :raw-available="cell.raw"
            :focus-mz="focusMz"
          />
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.feature-cell-plots {
  min-width: 0;
}
.cell-review-grid {
  display: grid;
  grid-template-columns: minmax(300px, 1fr) minmax(460px, 2fr);
  gap: 12px;
}
.table-scroll {
  max-height: 420px;
  overflow: auto;
}
</style>
