<script setup lang="ts">
import { ref, shallowRef, watch } from 'vue'
import { useWorkspaceReads } from '../../api/workspaceReads'
import type { Figure } from '../../api/types'
import { useWorkspace } from '../../stores/workspace'
import PlotView from '../../components/PlotView.vue'

const props = defineProps<{
  target: Record<string, unknown>
  rawAvailable: boolean
  focusMz?: number
}>()
const store = useWorkspace()
const source = ref('matrix')
const figure = shallowRef<Figure>()
const plot = ref<InstanceType<typeof PlotView>>()
const reads = useWorkspaceReads(
  () => [props.target, source.value],
  () => void load(),
)
const { loading, error } = reads

async function load() {
  figure.value = undefined
  const result = await reads.run((read) =>
    read<{ value: Figure }>('/analysis/cell-spectra', {
      cells: ['selected'],
      ...props.target,
      source: source.value,
    }),
  )
  if (result) figure.value = result.value
}
watch(
  () => props.target,
  () => {
    if (!props.rawAvailable && source.value !== 'matrix') source.value = 'matrix'
    else void load()
  },
  { immediate: true },
)
watch([source, () => store.current?.revision], load)
</script>

<template>
  <section aria-label="所选细胞质谱">
    <div class="actions">
      <label class="inline-field"
        >细胞谱
        <select v-model="source" aria-label="细胞谱来源">
          <option value="matrix">特征谱</option>
          <option value="apex" :disabled="!rawAvailable">峰顶扫描</option>
          <option value="window" :disabled="!rawAvailable">窗口合谱</option>
        </select>
      </label>
      <button v-if="focusMz && figure" class="preview" @click="plot?.focusMz(focusMz)">
        定位特征
      </button>
    </div>
    <p v-if="loading" role="status">正在读取细胞谱…</p>
    <p v-if="error" role="alert">
      {{ error }} <button class="preview" @click="load">重试读取细胞谱</button>
    </p>
    <PlotView v-if="figure" ref="plot" :figure="figure" name="reviewed-cell-spectrum" />
  </section>
</template>
