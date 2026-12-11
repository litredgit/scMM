<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Figure } from '../../../../api/types'
import PlotView from '../../../../components/PlotView.vue'
import { displayName } from '../../../../help/labels'
import { useAnalysisContext } from '../../composables/useAnalysisContext'

const props = defineProps<{ panel: string; embedding: string }>()
const { store, info, cluster, refreshAnalysis } = useAnalysisContext()
const figure = shallowRef<Figure>()
const clusterKey = ref('')
const reference = ref('')
const view = ref('profile')
const root = ref('')
const maxEdge = ref(0)
const anchors = ref('')
const parameter = ref('n_clusters')
const values = ref('2, 3, 4')
const repeats = ref(5)
const xComponent = ref(1)
const yComponent = ref<number | null>(2)
const top = ref(12)
const labelKey = ref('')
const kind = computed(() =>
  props.panel === 'clustering'
    ? view.value === 'trajectory'
      ? 'cluster_trajectory'
      : 'cluster_diagnostics'
    : 'pca_loadings',
)
const dimensions = computed(() => info.value?.embedding_dimensions?.[props.embedding] || 0)
const candidates = computed(() =>
  values.value
    .split(/[,，\s]+/)
    .filter(Boolean)
    .map(Number),
)
const valid = computed(() => {
  if (kind.value === 'pca_loadings')
    return (
      !!info.value?.loading_embeddings?.includes(props.embedding) &&
      typeof top.value === 'number' &&
      Number.isInteger(top.value) &&
      top.value >= 1 &&
      top.value <= 100 &&
      xComponent.value <= dimensions.value &&
      (yComponent.value === null ||
        (yComponent.value <= dimensions.value && xComponent.value !== yComponent.value))
    )
  if (!clusterKey.value || (view.value === 'reference' && !reference.value)) return false
  if (view.value === 'trajectory')
    return (
      dimensions.value >= 2 &&
      typeof maxEdge.value === 'number' &&
      Number.isFinite(maxEdge.value) &&
      maxEdge.value >= 0 &&
      anchors.value.split(/[,，\s]+/).filter(Boolean).length <= 100 &&
      !!info.value?.observations[clusterKey.value]?.includes(root.value)
    )
  if (
    (view.value === 'stability' || view.value === 'scan') &&
    (typeof cluster.random_state !== 'number' ||
      !Number.isInteger(cluster.random_state) ||
      cluster.random_state < 0 ||
      cluster.random_state > 2147483647)
  )
    return false
  if (view.value === 'stability')
    return (
      typeof repeats.value === 'number' &&
      Number.isInteger(repeats.value) &&
      repeats.value >= 1 &&
      repeats.value <= 12
    )
  return (
    view.value !== 'scan' ||
    (candidates.value.length > 0 &&
      candidates.value.length <= 12 &&
      candidates.value.every(Number.isFinite))
  )
})
const notes = computed(
  () => (figure.value?.layout.meta as { notes?: string[] } | undefined)?.notes ?? [],
)
watch(
  () => [props.embedding, props.panel, info.value?.token[0], info.value?.token[1]],
  () => {
    figure.value = undefined
  },
)
watch(
  () => [
    info.value?.token[0],
    info.value?.token[1],
    info.value?.cluster_labels,
    info.value?.observations,
    info.value?.feature_columns,
  ],
  () => {
    const clusterLabels = info.value?.cluster_labels ?? []
    const obs = info.value?.observations ?? {}
    const featureCols = info.value?.feature_columns ?? []
    if (clusterKey.value && !clusterLabels.includes(clusterKey.value)) clusterKey.value = ''
    if (reference.value && !(reference.value in obs)) reference.value = ''
    if (labelKey.value && !featureCols.includes(labelKey.value)) labelKey.value = ''
    if (root.value && !(obs[clusterKey.value] ?? []).includes(root.value)) root.value = ''
  },
)
watch(
  dimensions,
  (value) => {
    if (xComponent.value > value) xComponent.value = 1
    if (yComponent.value !== null && yComponent.value > value) yComponent.value = null
  },
  { immediate: true },
)
watch(clusterKey, () => {
  root.value = ''
})
watch([clusterKey, view], () => {
  figure.value = undefined
})
async function draw(saved = false) {
  const options =
    kind.value === 'pca_loadings'
      ? {
          embedding: props.embedding,
          x_component: xComponent.value,
          y_component: yComponent.value,
          label_key: labelKey.value || null,
          top: top.value,
        }
      : kind.value === 'cluster_trajectory'
        ? {
            cluster_key: clusterKey.value,
            embedding: props.embedding,
            root: root.value,
            max_edge: maxEdge.value,
            anchors: anchors.value.split(/[,，\s]+/).filter(Boolean),
          }
        : {
            cluster_key: clusterKey.value,
            reference: view.value === 'reference' ? reference.value : null,
            view: view.value,
            parameter: view.value === 'scan' ? parameter.value : null,
            candidates: view.value === 'scan' ? candidates.value : [],
            repeats: view.value === 'stability' ? repeats.value : 0,
            seed: cluster.random_state,
          }
  await store.analysisTransaction(async (api) => {
    const result = saved
      ? await api.read<Figure>(`/analysis/figures/${kind.value}`)
      : await api.command<Figure>('/analysis/plot', { kind: kind.value, options })
    if (result && api.isCurrent?.() !== false) {
      await refreshAnalysis(api)
      figure.value = result
    }
  })
}
</script>

<template>
  <details
    v-if="
      panel === 'clustering'
        ? info?.cluster_labels?.length
        : info?.loading_embeddings?.includes(embedding)
    "
  >
    <summary>{{ panel === 'clustering' ? '聚类诊断与参数比较' : 'PCA 特征载荷' }}</summary>
    <fieldset class="field-grid" :disabled="store.busy">
      <template v-if="panel === 'clustering'">
        <label
          >聚类标签<select v-model="clusterKey">
            <option value="">选择已有聚类</option>
            <option v-for="value in info?.cluster_labels ?? []" :key="value">{{ value }}</option>
          </select></label
        >
        <label
          >诊断图<select v-model="view">
            <option value="profile">簇大小与轮廓系数</option>
            <option value="reference">参考标签组成</option>
            <option value="stability">重抽样稳定性</option>
            <option value="scan">参数扫描</option>
            <option value="trajectory">定向簇中心树</option>
          </select></label
        >
        <label v-if="view === 'reference'"
          >参考标签<select v-model="reference">
            <option value="">选择参考分类列</option>
            <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
          </select></label
        >
        <label v-if="view === 'stability'">
          重抽样次数<input v-model.number="repeats" type="number" min="1" max="12" />
        </label>
        <template v-if="view === 'scan'">
          <label
            >扫描参数<select v-model="parameter">
              <option
                v-for="name in ['n_clusters', 'n_neighbors', 'eps', 'min_samples', 'resolution']"
                :key="name"
                :value="name"
              >
                {{ displayName(name) }}
              </option>
            </select></label
          >
          <label>候选参数（逗号分隔）<input v-model="values" /></label>
        </template>
        <template v-if="view === 'trajectory'">
          <label
            >根簇<select v-model="root">
              <option value="">选择根簇</option>
              <option
                v-for="name in (info?.observations[clusterKey] ?? []).filter(
                  (key) => key && key !== '-1',
                )"
                :key="name"
              >
                {{ name }}
              </option>
            </select></label
          >
          <label
            >最大连接距离（0 为不限）<input
              v-model.number="maxEdge"
              type="number"
              min="0"
              step="any"
          /></label>
          <label>手绘路径观测 ID（按顺序）<textarea v-model="anchors" rows="2" /></label>
        </template>
      </template>
      <template v-else>
        <label
          >横轴分量<select v-model.number="xComponent">
            <option v-for="value in dimensions" :key="value" :value="value">PC{{ value }}</option>
          </select></label
        >
        <label
          >纵轴分量<select v-model.number="yComponent">
            <option :value="null">一维条形图</option>
            <option
              v-for="value in dimensions"
              :key="value"
              :value="value"
              :disabled="value === xComponent"
            >
              PC{{ value }}
            </option>
          </select></label
        >
        <label>标注特征数<input v-model.number="top" type="number" min="1" max="100" /></label>
        <label
          >特征标注<select v-model="labelKey">
            <option value="">特征 ID</option>
            <option v-for="key in info?.feature_columns ?? []" :key="key">{{ key }}</option>
          </select></label
        >
      </template>
    </fieldset>
    <div class="actions">
      <button class="primary" :disabled="!valid || store.busy" @click="draw()">生成诊断图</button>
      <button
        class="preview"
        :disabled="!info?.figures.includes(kind) || store.busy"
        @click="draw(true)"
      >
        读取已保存诊断图
      </button>
    </div>
    <p v-for="note in notes" :key="note">{{ note }}</p>
    <PlotView v-if="figure" :figure="figure" :name="kind" />
  </details>
</template>
