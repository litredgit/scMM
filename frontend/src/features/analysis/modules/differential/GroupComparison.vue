<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Figure } from '../../../../api/types'
import PlotView from '../../../../components/PlotView.vue'
import { useAnalysisContext } from '../../composables/useAnalysisContext'

const { store, info, selectedFeatures, refreshAnalysis } = useAnalysisContext()
const figure = shallowRef<Figure>()
const kind = ref('forest')
const groupKey = ref('')
const groups = ref<string[]>([])
const control = ref('')
const layer = ref('')
const detectionLayer = ref('')
const replicateKey = ref('')
const choices = computed(() => (info.value?.observations[groupKey.value] ?? []).filter(Boolean))
watch(groupKey, () => {
  groups.value = []
  control.value = ''
})
watch(
  () => [info.value?.token[0], info.value?.token[1]],
  () => {
    figure.value = undefined
  },
)
watch(
  () => [info.value?.token[0], info.value?.token[1], info.value?.observations, info.value?.layers],
  () => {
    const obs = info.value?.observations ?? {}
    const layers = info.value?.layers ?? []
    if (groupKey.value && !(groupKey.value in obs)) groupKey.value = ''
    const validChoices = new Set((obs[groupKey.value] ?? []).filter(Boolean))
    groups.value = groups.value.filter((item) => validChoices.has(item))
    if (control.value && !groups.value.includes(control.value)) control.value = ''
    if (layer.value && !layers.includes(layer.value)) layer.value = ''
    if (detectionLayer.value && !layers.includes(detectionLayer.value)) detectionLayer.value = ''
    if (replicateKey.value && !(replicateKey.value in obs)) replicateKey.value = ''
  },
)
async function draw(saved = false) {
  await store.analysisTransaction(async (api) => {
    const value = saved
      ? await api.read<Figure>('/analysis/figures/group_comparison')
      : await api.command<Figure>('/analysis/plot', {
          kind: 'group_comparison',
          options: {
            kind: kind.value,
            group_key: groupKey.value,
            groups: groups.value,
            features: selectedFeatures.value,
            control: kind.value === 'forest' ? control.value || null : null,
            layer: layer.value || null,
            detection_layer: kind.value === 'bubble' ? detectionLayer.value || null : null,
            replicate_key: kind.value === 'forest' ? replicateKey.value || null : null,
          },
        })
    if (value && api.isCurrent?.() !== false) {
      await refreshAnalysis(api)
      figure.value = value
    }
  })
}
</script>

<template>
  <details>
    <summary>选定特征的分组气泡图与森林图</summary>
    <p>从特征选择区选取特征后，选择比较组。当前已选 {{ selectedFeatures.length }} 项。</p>
    <fieldset class="field-grid" :disabled="store.busy">
      <label
        >比较图<select v-model="kind">
          <option value="forest">相对对照的均值差与 Welch 区间</option>
          <option value="bubble">均值与原始强度检出率</option>
        </select></label
      >
      <label
        >比较分组列<select v-model="groupKey">
          <option value="">选择分组列</option>
          <option v-for="(_, name) in info?.observations" :key="name">{{ name }}</option>
        </select></label
      >
      <label
        >平均强度层<select v-model="layer">
          <option value="">当前矩阵</option>
          <option v-for="name in info?.layers ?? []" :key="name">{{ name }}</option>
        </select></label
      >
      <template v-if="kind === 'forest'">
        <label
          >对照组<select v-model="control">
            <option value="">选择对照</option>
            <option v-for="name in groups" :key="name">{{ name }}</option>
          </select></label
        >
        <label
          >独立重复列<select v-model="replicateKey">
            <option value="">按观测描述</option>
            <option v-for="(_, name) in info?.observations" :key="name">{{ name }}</option>
          </select></label
        >
      </template>
      <label v-else
        >可信原始检出层<select v-model="detectionLayer">
          <option value="">当前矩阵</option>
          <option v-for="name in info?.layers ?? []" :key="name">{{ name }}</option>
        </select></label
      >
    </fieldset>
    <fieldset class="check-list" :disabled="store.busy">
      <legend>比较组（2–12）</legend>
      <label v-for="name in choices" :key="name">
        <input
          type="checkbox"
          v-model="groups"
          :value="name"
          :disabled="groups.length >= 12 && !groups.includes(name)"
        />{{ name }}
      </label>
    </fieldset>
    <div class="actions">
      <button
        class="primary"
        :disabled="
          store.busy ||
          !selectedFeatures.length ||
          groups.length < 2 ||
          (kind === 'forest' && !groups.includes(control))
        "
        @click="draw()"
      >
        绘制分组比较
      </button>
      <button
        v-if="info?.figures.includes('group_comparison')"
        class="preview"
        :disabled="store.busy"
        @click="draw(true)"
      >
        读取已保存比较
      </button>
    </div>
    <PlotView v-if="figure" :figure="figure" name="group_comparison" />
  </details>
</template>
