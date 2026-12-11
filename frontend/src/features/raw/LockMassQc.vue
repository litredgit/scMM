<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Figure } from '../../api/types'
import PlotView from '../../components/PlotView.vue'
import { useWorkspace } from '../../stores/workspace'

const props = defineProps<{ sample: string }>()
const store = useWorkspace()
const target = ref('')
const search = ref(20)
const agreement = ref(3)
const hits = ref(1)
const intensity = ref(0)
const start = ref<number | ''>('')
const end = ref<number | ''>('')
const figure = shallowRef<Figure>()
const masses = computed(() =>
  target.value
    .split(/[,，\s]+/)
    .filter(Boolean)
    .map(Number),
)
watch(
  () => [store.current?.workspace_id, store.project?.path, props.sample],
  () => {
    figure.value = undefined
  },
)
async function draw() {
  const sample = props.sample
  const result = await store.inspect<{ value: Figure }>('/raw/lockmass-qc', {
    sample_id: sample,
    masses: masses.value,
    search_ppm: search.value,
    agreement_ppm: agreement.value,
    min_hits: hits.value,
    min_intensity: intensity.value,
    rt_range: start.value !== '' && end.value !== '' ? [start.value, end.value] : null,
  })
  if (sample === props.sample && result) figure.value = result.value
}
</script>
<template>
  <details v-if="sample" class="card">
    <summary>Lock mass 质控</summary>
    <p>填写已知锁离子，查看匹配覆盖率、偏差和候选校正残差。此操作只生成诊断图。</p>
    <fieldset class="field-grid" :disabled="store.busy">
      <label>锁离子 m/z<input v-model="target" placeholder="逗号分隔" /></label>
      <label
        >搜索容差（ppm）<input
          v-model.number="search"
          type="number"
          min="0.01"
          max="200"
          step="any"
      /></label>
      <label
        >一致性容差（ppm）<input
          v-model.number="agreement"
          type="number"
          min="0"
          max="50"
          step="any"
      /></label>
      <label
        >最少达成一致的离子数<input v-model.number="hits" type="number" min="1" max="12"
      /></label>
      <label>最低峰高<input v-model.number="intensity" type="number" min="0" step="any" /></label>
      <label>起始 RT（秒）<input v-model.number="start" type="number" min="0" step="any" /></label>
      <label>结束 RT（秒）<input v-model.number="end" type="number" min="0" step="any" /></label>
    </fieldset>
    <button
      class="primary"
      :disabled="
        store.busy ||
        !masses.length ||
        typeof hits !== 'number' ||
        !Number.isInteger(hits) ||
        hits < 1 ||
        masses.length < hits ||
        masses.length > 12 ||
        masses.some((mass) => !Number.isFinite(mass) || mass <= 0) ||
        typeof search !== 'number' ||
        !Number.isFinite(search) ||
        search <= 0 ||
        search > 200 ||
        typeof agreement !== 'number' ||
        !Number.isFinite(agreement) ||
        agreement < 0 ||
        agreement > 50 ||
        typeof intensity !== 'number' ||
        !Number.isFinite(intensity) ||
        intensity < 0 ||
        (start === '') !== (end === '') ||
        (start !== '' &&
          end !== '' &&
          (!Number.isFinite(start) || !Number.isFinite(end) || start >= end))
      "
      @click="draw"
    >
      计算质量偏差
    </button>
    <PlotView v-if="figure" :figure="figure" name="lockmass-qc" />
  </details>
</template>
