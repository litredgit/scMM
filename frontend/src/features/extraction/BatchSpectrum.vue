<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Batch, Figure } from '../../api/types'
import { useReadScope } from '../../api/readScope'
import { openCsvExport, openCsvText } from '../../api/csvExport'
import PlotView from '../../components/PlotView.vue'
import BatchFeatureTable from './BatchFeatureTable.vue'
import { useWorkspace } from '../../stores/workspace'

type Feature = {
  mz: number
  status: 'candidate' | 'retained' | 'unretained' | 'outside' | 'excluded'
  retained_samples: number
  detected_cells: number
  summed_intensity: number | null
  min_zero_fraction: number | null
  max_zero_fraction: number | null
}
type Spectrum = {
  figure: Figure
  features: Feature[]
  contributors: string[]
  source: { name: string } | null
}

const props = defineProps<{ batch: Batch }>()
const excluded = defineModel<Record<string, number[]>>('excluded', { default: () => ({}) })
const store = useWorkspace()
const sample = ref('')
const spectrum = shallowRef<Spectrum>()
const plot = ref<InstanceType<typeof PlotView>>()
const search = ref('')
const filter = ref('')
const order = ref('intensity')
const located = ref<number>()
const ambiguous = ref<Feature[]>([])
const page = ref(0)
const name = ref('')
const masses = ref('')
const selectionNote = ref('')
const selectionScope = computed(() =>
  props.batch.feature_strategy === 'independent' ? sample.value : '',
)
const removed = computed(() => new Set(excluded.value[selectionScope.value] ?? []))
function setExcluded(values: number[], exclude: boolean) {
  const next = new Set(removed.value)
  for (const value of values) {
    if (exclude) next.add(value)
    else next.delete(value)
  }
  excluded.value = { ...excluded.value, [selectionScope.value]: [...next] }
}
function applyMasses(exclude: boolean) {
  const values = masses.value
    .trim()
    .split(/[\s,;，；]+/)
    .filter(Boolean)
  const targets = (spectrum.value?.features ?? []).filter((row) => row.status !== 'outside')
  const matched: number[] = []
  const unresolved: string[] = []
  for (const text of values) {
    const mz = Number(text)
    if (!Number.isFinite(mz) || mz <= 0) {
      unresolved.push(`${text}（无效 m/z）`)
      continue
    }
    const exact = targets.find((row) => row.mz === mz)
    if (exact) {
      matched.push(exact.mz)
      continue
    }
    const hits = targets.filter((row) => Math.abs(row.mz - mz) <= mz * 5e-6)
    if (hits.length === 1) matched.push(hits[0]!.mz)
    else if (hits.length > 1)
      unresolved.push(`${text}（${hits.map((row) => row.mz.toPrecision(10)).join(' / ')}）`)
    else unresolved.push(`${text}（无匹配）`)
  }
  if (matched.length) setExcluded(matched, exclude)
  selectionNote.value = unresolved.length
    ? `请核对 ${unresolved.join('、')}`
    : `已${exclude ? '排除' : '纳入'} ${new Set(matched).size} 个特征`
}
function locateMz(mz: number) {
  located.value = mz
  plot.value?.focusMz(mz)
}
function choosePeak(mz: number) {
  ambiguous.value = []
  located.value = mz
  if (props.batch.prepare_only) setExcluded([mz], !removed.value.has(mz))
  else plot.value?.focusMz(mz)
  const index = visible.value.findIndex((row) => row.mz === mz)
  if (index >= 0) page.value = Math.floor(index / 25)
}
function selectPeak(event: {
  points: { customdata?: unknown; x?: number }[]
  xUnitsPerPixel?: number
}) {
  const mz = event.points.find((point) => typeof point.customdata === 'number')?.customdata
  if (typeof mz === 'number') return choosePeak(mz)
  const x = event.points[0]?.x
  if (x === undefined) return
  const matches = (spectrum.value?.features ?? []).filter(
    (row) => row.status !== 'outside' && Math.abs(row.mz - x) <= (event.xUnitsPerPixel ?? 0) * 6,
  )
  if (matches.length === 1) choosePeak(matches[0]!.mz)
  else if (matches.length > 1) ambiguous.value = matches
}
const samples = computed(() => props.batch.samples.filter((row) => row.spectrum_sha256))
const available = computed(() => !!props.batch.spectrum_sha256 || samples.value.length > 0)
watch(
  samples,
  (available) => {
    if (!props.batch.spectrum_sha256 && !available.some((row) => row.id === sample.value))
      sample.value = available[0]?.id ?? ''
  },
  { immediate: true },
)
const context = () => [
  store.current?.workspace_id,
  store.project?.path,
  props.batch.path,
  sample.value,
]
const reads = useReadScope(context)
const labels = {
  candidate: '候选峰',
  retained: '已保留',
  unretained: '未保留',
  outside: '提取范围外',
  excluded: '人工排除',
}
const visible = computed(() =>
  (spectrum.value?.features ?? [])
    .filter(
      (row) =>
        (!filter.value || (removed.value.has(row.mz) ? 'excluded' : row.status) === filter.value) &&
        String(row.mz).includes(search.value.trim()),
    )
    .sort(
      (a, b) =>
        (order.value === 'intensity'
          ? (b.summed_intensity ?? -Infinity) - (a.summed_intensity ?? -Infinity)
          : 0) || a.mz - b.mz,
    ),
)
watch([search, filter, order], () => {
  const index = visible.value.findIndex((row) => row.mz === located.value)
  page.value = index < 0 ? 0 : Math.floor(index / 25)
})
watch(
  () => [props.batch.path, sample.value],
  () => {
    spectrum.value = undefined
    page.value = 0
    selectionNote.value = ''
    located.value = undefined
    ambiguous.value = []
    if (props.batch.prepare_only) void draw()
  },
)

async function draw() {
  const accept = reads.begin()
  const result = await store.inspect<{ value: Spectrum }>(
    '/extraction/spectrum',
    { path: props.batch.path, sample_id: sample.value || null },
    accept,
  )
  if (accept() && result) {
    spectrum.value = result.value
    name.value = `${sample.value ? samples.value.find((row) => row.id === sample.value)?.name : '批次'} m/z 清单`
    page.value = 0
  }
}

const displayFigure = computed(() => {
  const result = spectrum.value?.figure
  if (!result || !props.batch.prepare_only) return result
  return {
    ...result,
    data: (result.data as Record<string, unknown>[]).map((trace) => {
      if (!Array.isArray(trace.customdata)) return trace
      return {
        ...trace,
        marker: {
          ...(trace.marker as object),
          symbol: trace.customdata.map((mz) =>
            removed.value.has(Number(mz)) ? 'x' : 'circle-open',
          ),
        },
      }
    }),
  }
})

async function saveList() {
  const result = await store.command('/extraction/spectrum/save-list', {
    path: props.batch.path,
    sample_id: sample.value || null,
    name: name.value,
  })
  if (result) store.notice = '清单已加入此项目的特征来源。'
}

const retainedPeaks = computed(() =>
  (spectrum.value?.features ?? []).filter(
    (row) =>
      row.status !== 'outside' && !removed.value.has(row.mz) && row.summed_intensity !== null,
  ),
)
function exportRetainedPeaks() {
  const source = spectrum.value
  const rows = retainedPeaks.value
  const quick = [...rows]
    .sort((a, b) => b.summed_intensity! - a.summed_intensity! || a.mz - b.mz)
    .slice(0, 20)
    .sort((a, b) => a.mz - b.mz)
  const csv = (peaks: Feature[]) =>
    new Blob(['mz,intensity\n', ...peaks.map((peak) => `${peak.mz},${peak.summed_intensity}\n`)], {
      type: 'text/csv;charset=utf-8',
    })
  openCsvExport({
    filename: 'retained-summed-peaks.csv',
    isCurrent: () => source === spectrum.value && rows === retainedPeaks.value,
    load: async () => csv(rows),
    quick: async () => csv(quick),
  })
}
function exportFeatures() {
  const source = spectrum.value
  const meta = source?.figure.layout.meta as { export_tables?: { features?: string } } | undefined
  if (meta?.export_tables?.features)
    openCsvText(
      'extraction-features.csv',
      meta.export_tables.features,
      () => source === spectrum.value,
    )
}
</script>

<template>
  <section class="batch-spectrum">
    <div class="actions">
      <h3>叠加谱与特征</h3>
      <template v-if="available">
        <label v-if="samples.length" class="inline-field">
          谱图来源
          <select v-model="sample" :disabled="store.busy">
            <option value="" :disabled="!batch.spectrum_sha256">批次叠加谱</option>
            <option v-for="row in samples" :key="row.id" :value="row.id">{{ row.name }}</option>
          </select>
        </label>
        <button
          :class="{ preview: !spectrum }"
          :disabled="store.busy || (!sample && !batch.spectrum_sha256)"
          @click="spectrum ? (spectrum = undefined) : draw()"
        >
          {{ spectrum ? '收起叠加谱' : '查看叠加谱' }}
        </button>
      </template>
    </div>
    <p v-if="!available" class="muted">此批次没有叠加谱产物。新批次会记录叠加谱及特征。</p>
    <template v-if="spectrum">
      <p class="muted">
        {{ spectrum.source?.name ?? '叠加谱寻峰' }} · 共
        {{ spectrum.contributors.length }} 个合谱样本
        <template v-if="batch.prepare_only"> · 点击谱图中的峰可直接切换纳入/排除</template>
      </p>
      <div class="spectrum-grid">
        <PlotView
          v-if="displayFigure"
          ref="plot"
          :figure="displayFigure"
          name="extraction-summed-spectrum"
          pick-x
          @point-click="selectPeak"
        />
        <BatchFeatureTable
          v-model:masses="masses"
          v-model:search="search"
          v-model:filter="filter"
          v-model:order="order"
          v-model:page="page"
          v-model:name="name"
          :busy="store.busy"
          :prepare-only="Boolean(batch.prepare_only)"
          :labels="labels"
          :removed="removed"
          :retained-peaks-count="retainedPeaks.length"
          :selection-note="selectionNote"
          :ambiguous="ambiguous"
          :visible="visible"
          :located="located"
          @apply-masses="applyMasses"
          @export-retained-peaks="exportRetainedPeaks"
          @choose-peak="choosePeak"
          @locate-mz="locateMz"
          @set-excluded="setExcluded"
          @save-list="saveList"
          @export-features="exportFeatures"
        />
      </div>
    </template>
  </section>
</template>

<style scoped>
.batch-spectrum h3 {
  margin: 0;
}
.spectrum-grid {
  display: grid;
  gap: 12px;
  grid-template-columns: minmax(0, 2fr) minmax(290px, 1fr);
  align-items: start;
}
</style>
