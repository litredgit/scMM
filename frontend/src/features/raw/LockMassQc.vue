<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Figure } from '../../api/types'
import PlotView from '../../components/PlotView.vue'
import { useReadScope } from '../../api/readScope'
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
const reads = useReadScope(() => [store.current?.workspace_id, store.project?.path, props.sample])
async function draw() {
  const accept = reads.begin()
  const result = await store.inspect<{ value: Figure }>(
    '/raw/lockmass-qc',
    {
      sample_id: props.sample,
      masses: masses.value,
      search_ppm: search.value,
      agreement_ppm: agreement.value,
      min_hits: hits.value,
      min_intensity: intensity.value,
      rt_range: start.value !== '' && end.value !== '' ? [start.value, end.value] : null,
    },
    accept,
  )
  if (accept() && result) figure.value = result.value
}
const disabledReason = computed(() => {
  if (store.busy) return '当前有任务运行'
  if (!masses.value.length) return '请先输入至少一个锁离子 m/z'
  if (masses.value.length > 12 || masses.value.some((mass) => !Number.isFinite(mass) || mass <= 0))
    return '锁离子须为 1–12 个正数 m/z'
  if (typeof hits.value !== 'number' || !Number.isInteger(hits.value) || hits.value < 1)
    return '最少达成一致离子数须为正整数'
  if (masses.value.length < hits.value) return '锁离子数量少于最少一致离子数'
  if (
    typeof search.value !== 'number' ||
    !Number.isFinite(search.value) ||
    search.value <= 0 ||
    search.value > 200
  )
    return '搜索容差须在 0.01–200 ppm 之间'
  if (
    typeof agreement.value !== 'number' ||
    !Number.isFinite(agreement.value) ||
    agreement.value < 0 ||
    agreement.value > 50
  )
    return '一致性容差须在 0–50 ppm 之间'
  if (
    typeof intensity.value !== 'number' ||
    !Number.isFinite(intensity.value) ||
    intensity.value < 0
  )
    return '最低峰高不能为负'
  if ((start.value === '') !== (end.value === '')) return '请同时填写起始和结束 RT'
  if (
    start.value !== '' &&
    end.value !== '' &&
    (!Number.isFinite(start.value) || !Number.isFinite(end.value) || start.value >= end.value)
  )
    return '结束 RT 须大于起始 RT'
  return ''
})
</script>
<template>
  <details v-if="sample" class="card">
    <summary>Lock mass 质控</summary>
    <div class="field-grid">
      <label
        ><FieldLabel name="锁离子 m/z" text="填写已知参考锁离子 m/z，逗号分隔。" /><input
          v-model="target"
          placeholder="逗号分隔"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="搜索容差（ppm）" /><input
          v-model.number="search"
          type="number"
          min="0.01"
          max="200"
          step="any"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="一致性容差（ppm）" /><input
          v-model.number="agreement"
          type="number"
          min="0"
          max="50"
          step="any"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="最少达成一致的离子数" /><input
          v-model.number="hits"
          type="number"
          min="1"
          max="12"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="最低峰高" /><input
          v-model.number="intensity"
          type="number"
          min="0"
          step="any"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="起始 RT（秒）" /><input
          v-model.number="start"
          type="number"
          min="0"
          step="any"
          :disabled="store.busy"
      /></label>
      <label
        ><FieldLabel name="结束 RT（秒）" /><input
          v-model.number="end"
          type="number"
          min="0"
          step="any"
          :disabled="store.busy"
      /></label>
    </div>
    <div class="actions">
      <button class="preview" :disabled="!!disabledReason" :title="disabledReason" @click="draw">
        计算质量偏差
      </button>
      <span v-if="disabledReason" class="muted">{{ disabledReason }}</span>
    </div>
    <PlotView v-if="figure" :figure="figure" name="lockmass-qc" />
  </details>
</template>
