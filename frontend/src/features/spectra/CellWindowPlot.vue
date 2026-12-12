<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useWorkspaceReads } from '../../api/workspaceReads'
import type { Figure } from '../../api/types'
import PlotView from '../../components/PlotView.vue'
import { spectrumVector } from '../../components/spectrumPresentation'
import CellSpectrum from './CellSpectrum.vue'
import { formatTime } from '../../help/time'

type CellWindow = { start: number; stop: number; apex: number; scan: number }
type WindowSource = {
  scmm_chromatogram?: boolean
  net_diagnostics?: Figure
  sample_id?: string
  batch_path?: string
  preview_artifact?: string
  created_at?: string
  cell_windows?: CellWindow[]
  input_identity?: Record<string, unknown>
  parameters?: { ms_level?: number }
  provenance?: { selection?: { ms_level?: number } }
}
const props = defineProps<{
  figure: Figure
  name: string
  selectRange?: boolean
  linkedViewport?: Record<string, unknown>
  initialScan?: number
  initialTarget?: Record<string, unknown>
  focusMz?: number
}>()
const emit = defineEmits<{ range: [[number, number]]; viewport: [Record<string, unknown>] }>()
const meta = computed(() => (props.figure.layout.meta ?? {}) as WindowSource)
const recorded = shallowRef<WindowSource>()
const enabled = ref(false)
const showNet = ref(false)
const selected = ref<CellWindow>()
const generation = ref(0)
const reads = useWorkspaceReads(
  () => [generation.value, enabled.value],
  () => {
    if (enabled.value && !evidence.value) void readWindows()
  },
)
const { error, loading } = reads
const compatible = computed(
  () =>
    !!meta.value.cell_windows ||
    (meta.value.scmm_chromatogram &&
      !!meta.value.sample_id &&
      !!meta.value.input_identity &&
      (meta.value.parameters?.ms_level ?? meta.value.provenance?.selection?.ms_level) === 1),
)
const evidence = computed(() => (meta.value.cell_windows ? meta.value : recorded.value))
const windows = computed(() => evidence.value?.cell_windows ?? [])
watch(
  () => props.figure,
  () => {
    generation.value++
    showNet.value = false
    recorded.value = undefined
    selected.value = windows.value.find((cell) => cell.scan === props.initialScan)
    enabled.value = !!meta.value.cell_windows
  },
  { immediate: true },
)
watch(
  () => props.initialScan,
  (scan) => {
    selected.value = windows.value.find((cell) => cell.scan === scan)
    if (selected.value) enabled.value = true
  },
)

async function toggle() {
  enabled.value = !enabled.value
  if (!enabled.value) {
    selected.value = undefined
    return
  }
  await readWindows()
}
async function readWindows() {
  if (evidence.value || !compatible.value) return
  const value = await reads.run((read) =>
    read<WindowSource>('/extraction/windows', {
      sample_id: meta.value.sample_id,
      input_identity: meta.value.input_identity,
    }),
  )
  if (value) {
    recorded.value = value
    if (props.initialScan !== undefined)
      selected.value = value.cell_windows?.find((cell) => cell.scan === props.initialScan)
  }
  if (value) recorded.value = value
}

const shown = computed(() => {
  if (!compatible.value) return props.figure
  const figure = props.figure
  const layout = { ...figure.layout }
  const hasOwnWindows = !!meta.value.cell_windows
  const shapes = (
    hasOwnWindows ? [] : [...((layout.shapes ?? []) as Record<string, unknown>[])]
  ) as Record<string, unknown>[]
  if (!enabled.value) return { ...figure, layout: { ...layout, shapes } }
  const first = (figure.data as Record<string, unknown>[]).find(
    (trace) => spectrumVector(trace.x) && spectrumVector(trace.y),
  )
  if (!first) return figure
  const x = spectrumVector(first.x) as number[]
  const y = spectrumVector(first.y) as number[]
  const visible = x.length
    ? windows.value.filter((cell) => cell.stop >= x[0]! && cell.start <= x[x.length - 1]!)
    : []
  const axes = Object.keys(layout).filter((key) => /^xaxis\d*$/.test(key))
  for (const axis of axes) {
    const suffix = axis.slice(5)
    for (const cell of visible) {
      shapes.push({
        type: 'rect',
        xref: 'x' + suffix,
        yref: 'y' + suffix + ' domain',
        x0: Math.max(cell.start, x[0]!),
        x1: Math.min(cell.stop, x[x.length - 1]!),
        y0: 0,
        y1: 1,
        fillcolor: '#23856d',
        opacity: cell.scan === selected.value?.scan ? 0.27 : 0.1,
        line: { width: 0 },
        layer: 'below',
      })
    }
  }
  const apices = visible.filter((cell) => cell.apex >= x[0]! && cell.apex <= x[x.length - 1]!)
  function signalAt(rt: number) {
    let low = 0
    let high = x.length - 1
    while (low < high) {
      const middle = (low + high) >>> 1
      if (x[middle]! < rt) low = middle + 1
      else high = middle
    }
    return y[low]
  }
  const data = [...figure.data]
  if (apices.length)
    data.push({
      type: 'scatter',
      mode: 'markers',
      x: apices.map((cell) => cell.apex),
      y: apices.map((cell) => signalAt(cell.apex)),
      customdata: apices.map((cell) => ({ cellScan: cell.scan })),
      name: 'Cell apices',
      marker: { size: 6, color: '#176b55' },
      showlegend: false,
      hovertemplate: 'Apex scan %{customdata.cellScan}<extra></extra>',
    })
  return { ...figure, data, layout: { ...layout, shapes } }
})
function pick(event: { points: { customdata?: unknown; x?: number }[] }) {
  if (!enabled.value || props.selectRange) return
  const point = event.points[0]
  const scan = (point?.customdata as { cellScan?: number } | undefined)?.cellScan
  const time = point?.x
  const matches = windows.value.filter((cell) =>
    scan !== undefined
      ? cell.scan === scan
      : time !== undefined && time >= cell.start && time <= cell.stop,
  )
  if (matches.length === 1)
    selected.value = selected.value?.scan === matches[0]?.scan ? undefined : matches[0]
}
const target = computed(() => ({
  sample_id: evidence.value?.sample_id,
  batch_path: evidence.value?.batch_path ?? '',
  preview_artifact: evidence.value?.preview_artifact ?? '',
  apex_scan: selected.value?.scan,
}))
</script>

<template>
  <details
    v-if="meta.net_diagnostics"
    class="cell-net"
    :open="showNet"
    @toggle="showNet = ($event.target as HTMLDetailsElement).open"
  >
    <summary>净信号与阈值</summary>
    <PlotView v-if="showNet" :figure="meta.net_diagnostics" :name="name + '-net'" />
  </details>
  <div v-if="compatible" class="actions">
    <button class="preview" :aria-pressed="enabled" @click="toggle">显示细胞窗口</button>
    <button v-if="selected" @click="selected = undefined">收起细胞谱</button>
    <span v-if="enabled && loading" role="status">正在读取细胞窗口…</span>
    <span v-if="enabled && error" role="alert"
      >{{ error }} <button class="preview" @click="readWindows">重试</button></span
    >
    <span v-if="enabled && evidence?.created_at">批次 {{ formatTime(evidence.created_at) }}</span>
    <span v-else-if="enabled && evidence?.preview_artifact">预览窗口</span>
    <span v-if="enabled && evidence && !windows.length">没有可用的细胞窗口。</span>
    <label v-if="enabled && windows.length" class="inline-field"
      >峰顶扫描
      <select
        aria-label="选择细胞窗口"
        :value="selected?.scan ?? ''"
        @change="
          selected = windows.find(
            (cell) => String(cell.scan) === ($event.target as HTMLSelectElement).value,
          )
        "
      >
        <option value="">请选择</option>
        <option v-for="cell in windows" :key="cell.scan" :value="cell.scan">
          {{ cell.scan }} · {{ (cell.apex / 60).toFixed(3) }} min
        </option>
      </select>
    </label>
  </div>
  <PlotView
    :key="name"
    :figure="shown"
    :name="name"
    :linked-viewport="linkedViewport"
    :select-range="selectRange"
    :pick-x="enabled"
    @range="emit('range', $event)"
    @viewport="emit('viewport', $event)"
    @point-click="pick"
  />
  <CellSpectrum
    v-if="enabled && selected"
    :target="initialTarget && selected.scan === initialScan ? initialTarget : target"
    :raw-available="true"
    :focus-mz="focusMz"
  />
</template>
