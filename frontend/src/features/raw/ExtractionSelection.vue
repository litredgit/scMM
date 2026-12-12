<script setup lang="ts">
import { ref, watch } from 'vue'
import { useReadScope } from '../../api/readScope'
import { useWorkspace } from '../../stores/workspace'
const props = defineProps<{ sample: string; summary?: Record<string, unknown> }>()
const model = defineModel<Record<string, unknown>>({ required: true })
const emit = defineEmits<{ edited: [] }>()
const store = useWorkspace()
const hints = ref<{ windows: number[][]; resolutions: number[]; note: string }>()
const reads = useReadScope(() => [store.current?.workspace_id, store.project?.path, props.sample])
watch(
  () => props.sample,
  () => {
    hints.value = undefined
  },
)
async function read() {
  const accept = reads.begin()
  const value = await store.read<typeof hints.value>(
    `/raw/acquisition?sample_id=${encodeURIComponent(props.sample)}`,
    undefined,
    accept,
  )
  if (accept() && value) hints.value = value
}
async function detect() {
  const sample = props.sample
  const result = await store.command<{ range: number[] }>('/raw/range', { sample_id: sample })
  if (result && sample === props.sample) {
    model.value.mz_min = result.range[0]
    model.value.mz_max = result.range[1]
    emit('edited')
  }
}
function bound(key: string, index: number, event: Event) {
  const bounds = [
    ...((model.value[key] as number[] | null) ??
      (key === 'rt_range'
        ? [Number(props.summary?.rt_min_seconds ?? 0), Number(props.summary?.rt_max_seconds ?? 0)]
        : [0, Number(props.summary?.scan_count ?? 1) - 1])),
  ]
  bounds[index] = Number((event.target as HTMLInputElement).value)
  if (bounds[0]! > bounds[1]!) bounds[1 - index] = bounds[index]!
  model.value[key] = bounds
  emit('edited')
}
</script>
<template>
  <details v-if="sample" class="parameter-section">
    <summary>逐文件范围与采集信息</summary>
    <template v-if="summary">
      <div v-for="key in ['rt_range', 'frame_range']" :key="key" class="range-slider-group">
        <div class="range-slider-head">
          <span>{{ key === 'rt_range' ? '保留时间范围（秒）' : '原始帧范围' }}</span>
          <small class="muted">
            {{
              (model[key] as number[] | null)?.[0] ??
              (key === 'rt_range' ? Number(summary.rt_min_seconds ?? 0).toFixed(1) : 0)
            }}
            –
            {{
              (model[key] as number[] | null)?.[1] ??
              (key === 'rt_range'
                ? Number(summary.rt_max_seconds ?? 0).toFixed(1)
                : Number(summary.scan_count ?? 1) - 1)
            }}
          </small>
        </div>
        <div class="range-sliders">
          <input
            v-for="i in [0, 1]"
            :key="i"
            type="range"
            :aria-label="`${key}_slider_${i}`"
            :min="key === 'rt_range' ? Number(summary.rt_min_seconds ?? 0) : 0"
            :max="
              key === 'rt_range'
                ? Number(summary.rt_max_seconds ?? 0)
                : Number(summary.scan_count ?? 1) - 1
            "
            :step="key === 'rt_range' ? 'any' : 1"
            :value="
              (model[key] as number[] | null)?.[i] ??
              (i === 0
                ? key === 'rt_range'
                  ? Number(summary.rt_min_seconds ?? 0)
                  : 0
                : key === 'rt_range'
                  ? Number(summary.rt_max_seconds ?? 0)
                  : Number(summary.scan_count ?? 1) - 1)
            "
            :disabled="store.busy"
            @input="bound(key, i, $event)"
          />
        </div>
      </div>
    </template>
    <p v-if="summary" class="muted">
      原始检测 {{ Number(summary.mz_min).toFixed(4) }}–{{ Number(summary.mz_max).toFixed(4) }} m/z ·
      当前表单
      {{ model.mz_min != null && model.mz_min !== '' ? Number(model.mz_min).toFixed(4) : '—' }}–{{
        model.mz_max != null && model.mz_max !== '' ? Number(model.mz_max).toFixed(4) : '—'
      }}
      m/z
    </p>
    <div class="actions">
      <button
        :disabled="store.busy || !summary"
        :title="!summary ? '请先打开原始文件' : ''"
        @click="detect"
      >
        重新检测 m/z 范围
      </button>
      <button :disabled="store.busy" @click="read">读取采集信息</button>
    </div>
    <dl v-if="hints" class="detail-list">
      <div>
        <dt>采集质量窗</dt>
        <dd>{{ hints.windows.map((v) => v.join('–')).join('；') || '未读取到' }} m/z</dd>
      </div>
      <div>
        <dt>分辨率记录值</dt>
        <dd>{{ hints.resolutions.join('、') || '未读取到' }}</dd>
      </div>
      <div v-if="hints.note">
        <dt>说明</dt>
        <dd>{{ hints.note }}</dd>
      </div>
    </dl>
  </details>
</template>
<style scoped>
.range-slider-group {
  margin: 8px 0;
}
.range-slider-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 4px;
}
.range-sliders {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
</style>
