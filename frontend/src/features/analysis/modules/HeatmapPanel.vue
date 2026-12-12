<script setup lang="ts">
import { colorScales } from '../../../components/plotColors'
import CalculationPanel from '../components/CalculationPanel.vue'
import { displayName } from '../../../help/labels'
import { useViewState } from '../../../api/viewState'
import { useReadScope } from '../../../api/readScope'
import { ref, computed, watch, shallowRef } from 'vue'
import PlotScope, { type Scope } from '../components/PlotScope.vue'
import { useAnalysisContext } from '../composables/useAnalysisContext'
import PlotView from '../../../components/PlotView.vue'
import type { Figure } from '../../../api/types'
const linkageMethod = ref('average'),
  distance = ref('euclidean'),
  aggregateMethod = ref('mean')
const { store, info, selectedFeatures, refreshAnalysis } = useAnalysisContext()
const scope = ref<Scope>({ group_key: 'group', groups: null, sample_key: 'sample', samples: null })
const colorscale = ref('RdBu'),
  colorMin = ref<number | ''>(''),
  colorMax = ref<number | ''>('')
const applied = ref('')
const signature = computed(() =>
  JSON.stringify([
    features.value,
    group.value,
    sample.value,
    equal.value,
    zscore.value,
    rows.value,
    columns.value,
    layer.value,
    scope.value,
    colorscale.value,
    colorMin.value,
    colorMax.value,
    linkageMethod.value,
    distance.value,
    aggregateMethod.value,
  ]),
)
const features = ref(''),
  group = ref(''),
  sample = ref(''),
  equal = ref(false),
  zscore = ref(true),
  rows = ref(true),
  columns = ref(false),
  layer = ref<string | null>(null),
  figure = shallowRef<Figure>()
const featureReads = useReadScope(() => [
  store.current?.workspace_id,
  store.project?.dataset?.id,
  store.project?.dataset?.revision,
  features.value,
])
async function useAnnotated() {
  const accept = featureReads.begin()
  const value = await store.read<{ features: string[] }>(
    '/analysis/annotated-features',
    undefined,
    accept,
  )
  if (accept() && value) features.value = value.features.join('\n')
}
const markerGroups = ref<string[]>([])
const markerGroup = ref('')
watch(
  () => [store.current?.workspace_id, store.current?.revision],
  () => {
    markerGroups.value = []
    markerGroup.value = ''
  },
)
async function useMarkers() {
  const accept = featureReads.begin()
  const query = markerGroup.value ? '?' + new URLSearchParams({ group: markerGroup.value }) : ''
  const result = await store.read<{ groups: string[]; features: string[] }>(
    '/analysis/marker-features' + query,
    undefined,
    accept,
  )
  if (!accept() || !result) return
  markerGroups.value = result.groups
  if (markerGroup.value) {
    features.value = result.features.join('\n')
    if (!result.features.length) store.notice = '所选分组没有正权重 Marker。'
  }
}
async function draw() {
  const requested = signature.value
  await store.analysisTransaction(async (api) => {
    const value = await api.command<Figure>('/analysis/plot', {
      kind: 'heatmap',
      options: {
        linkage_method: linkageMethod.value,
        distance: distance.value,
        aggregate_method: aggregateMethod.value,
        features: [
          ...new Set(
            features.value
              .split(/[\n,;]+/)
              .map((v) => v.trim())
              .filter(Boolean),
          ),
        ],
        layer: layer.value,
        group_key: group.value || null,
        sample_key: sample.value || scope.value.sample_key,
        equal_samples: equal.value,
        zscore: zscore.value,
        cluster_rows: rows.value,
        cluster_columns: columns.value,
        scope: scope.value,
        colorscale: colorscale.value,
        color_min: colorMin.value === '' ? null : colorMin.value,
        color_max: colorMax.value === '' ? null : colorMax.value,
      },
    })
    if (value && api.isCurrent?.() !== false) {
      figure.value = value
      applied.value = requested
      await refreshAnalysis(api)
    }
  })
}
async function readSaved() {
  await store.analysisTransaction(async (api) => {
    const value = await api.read<Figure>('/analysis/figures/heatmap')
    if (!value || api.isCurrent?.() === false) return
    const parameters = (value.layout.meta as { parameters?: Record<string, unknown> } | undefined)
      ?.parameters
    if (parameters) {
      linkageMethod.value = String(parameters.linkage_method ?? 'average')
      distance.value = String(parameters.distance ?? 'euclidean')
      aggregateMethod.value = String(parameters.aggregate_method ?? 'mean')
      if (Array.isArray(parameters.features)) features.value = parameters.features.join('\n')
      group.value = typeof parameters.group_key === 'string' ? parameters.group_key : ''
      sample.value = typeof parameters.sample_key === 'string' ? parameters.sample_key : ''
      layer.value = typeof parameters.layer === 'string' ? parameters.layer : null
      for (const [name, target] of [
        ['equal_samples', equal],
        ['zscore', zscore],
        ['cluster_rows', rows],
        ['cluster_columns', columns],
      ] as const)
        if (typeof parameters[name] === 'boolean') target.value = parameters[name] as boolean
      scope.value = parameters.scope
        ? (parameters.scope as Scope)
        : { group_key: 'group', groups: null, sample_key: 'sample', samples: null }
      if (typeof parameters.colorscale === 'string') colorscale.value = parameters.colorscale
      colorMin.value = typeof parameters.color_min === 'number' ? parameters.color_min : ''
      colorMax.value = typeof parameters.color_max === 'number' ? parameters.color_max : ''
    }
    figure.value = value
    applied.value = signature.value
  })
}
watch(
  () =>
    JSON.stringify([store.current?.workspace_id, store.project?.path, store.project?.dataset?.id]),
  () => {
    figure.value = undefined
    features.value = ''
    scope.value = { group_key: 'group', groups: null, sample_key: 'sample', samples: null }
  },
)
useViewState('heatmap', {
  linkageMethod,
  distance,
  aggregateMethod,
  features,
  group,
  sample,
  equal,
  zscore,
  rows,
  columns,
  layer,
  scope,
  colorscale,
  colorMin,
  colorMax,
  applied,
})
</script>
<template>
  <div class="card analysis-module-split">
    <CalculationPanel :has-result="!!figure">
      <h2>特征热图</h2>
      <label class="field"
        >特征编号（换行或逗号分隔）<textarea v-model="features" rows="4" />
      </label>
      <div class="actions">
        <button
          :disabled="store.busy || !selectedFeatures.length"
          :title="!selectedFeatures.length ? '请先在特征选择中勾选特征' : ''"
          @click="features = selectedFeatures.join('\n')"
        >
          使用已选特征（{{ selectedFeatures.length }}）</button
        ><button :disabled="store.busy" @click="useAnnotated">使用已注释特征</button>
      </div>
      <div v-if="markerGroups.length" class="actions">
        <select v-model="markerGroup" aria-label="分类 Marker 分组" :disabled="store.busy">
          <option value="">选择分类 Marker 分组</option>
          <option v-for="item in markerGroups" :key="item" :value="item">{{ item }}</option>
        </select>
        <button :disabled="store.busy || !markerGroup" @click="useMarkers">
          使用该组前 50 个正向 Marker
        </button>
      </div>
      <div class="field-grid">
        <label
          >强度层<select v-model="layer">
            <option :value="null">当前矩阵</option>
            <option v-for="key in info?.layers" :key="key" :value="key">
              {{ displayName(key) }}
            </option>
          </select></label
        ><label
          >列汇总<select v-model="group" aria-label="列汇总">
            <option value="">逐细胞</option>
            <option :value="scope.sample_key">按样本均值</option>
            <option :value="scope.group_key">按组均值</option>
            <option
              v-for="(_, key) in info?.observations"
              v-show="key !== scope.sample_key && key !== scope.group_key"
              :key="key"
              :value="key"
            >
              {{ displayName(String(key)) }}
            </option>
          </select></label
        ><label
          >均值的样本权重列<select v-model="sample" aria-label="均值的样本权重列">
            <option value="">使用作图样本列</option>
            <option v-for="(_, key) in info?.observations" :key="key" :value="key">
              {{ displayName(String(key)) }}
            </option>
          </select></label
        ><label
          >均值权重<select v-model="equal" aria-label="均值权重">
            <option :value="false">细胞等权</option>
            <option :value="true">样本等权</option>
          </select></label
        ><label
          >行标准分<select v-model="zscore" aria-label="行标准分">
            <option :value="true">启用</option>
            <option :value="false">关闭</option>
          </select></label
        ><label
          >特征聚类<select v-model="rows" aria-label="特征聚类">
            <option :value="true">启用</option>
            <option :value="false">关闭</option>
          </select></label
        ><label
          >细胞或分组聚类<select v-model="columns" aria-label="细胞或分组聚类">
            <option :value="true">启用</option>
            <option :value="false">关闭</option>
          </select></label
        >
        <label
          >热图色板<select v-model="colorscale" aria-label="热图色板">
            <option value="RdBu">蓝白红</option>
            <option value="PuOr">紫白橙</option>
            <option
              v-for="scale in colorScales.filter((scale) => !['RdBu', 'PuOr'].includes(scale))"
              :key="scale"
            >
              {{ scale }}
            </option>
          </select></label
        >
        <label
          >色阶下限（空为自动）<input
            v-model.number="colorMin"
            type="number"
            step="any"
            aria-label="热图色阶下限"
        /></label>
        <label
          >色阶上限（空为自动）<input
            v-model.number="colorMax"
            type="number"
            step="any"
            aria-label="热图色阶上限"
        /></label>
      </div>
      <details>
        <summary>聚类与聚合高级参数</summary>
        <div class="field-grid">
          <label
            >聚类连接方法<select v-model="linkageMethod" :disabled="store.busy">
              <option value="average">平均连接（Average）</option>
              <option value="complete">完全连接（Complete）</option>
              <option value="single">单连接（Single）</option>
              <option value="ward">Ward 最小方差</option>
            </select></label
          >
          <label
            >聚类距离<select v-model="distance" :disabled="store.busy">
              <option value="euclidean">欧氏距离</option>
              <option value="cityblock">曼哈顿距离</option>
              <option value="cosine">余弦距离</option>
              <option value="correlation">相关距离</option>
            </select></label
          >
          <label
            >分组聚合<select v-model="aggregateMethod" :disabled="store.busy">
              <option value="mean">均值</option>
              <option value="median">中位数</option>
              <option value="sum">总和</option>
            </select></label
          >
        </div>
      </details>
      <PlotScope
        v-model="scope"
        :observations="info?.observations ?? {}"
        :disabled="store.busy"
        ordered
      />
      <div class="actions">
        <button
          class="primary"
          :disabled="
            store.busy ||
            !features.trim() ||
            scope.groups?.length === 0 ||
            scope.samples?.length === 0
          "
          :title="
            !features.trim()
              ? '请先输入或选取至少一个特征'
              : scope.groups?.length === 0 || scope.samples?.length === 0
                ? '作图范围不能为空'
                : ''
          "
          @click="draw"
        >
          生成热图
        </button>
        <button v-if="info?.figures.includes('heatmap')" :disabled="store.busy" @click="readSaved">
          读取已保存热图
        </button>
      </div>
    </CalculationPanel>
    <section class="analysis-visualization">
      <p v-if="figure && signature !== applied" role="status">
        设置已编辑，点击“生成热图”应用；当前显示和下载仍使用上次成功生成的图。
      </p>
      <PlotView v-if="figure" :figure="figure" name="heatmap" />
      <p v-else class="empty-state">选择特征与显示设置，生成热图。</p>
    </section>
  </div>
</template>
