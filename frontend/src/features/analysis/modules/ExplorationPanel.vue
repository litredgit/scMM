<script setup lang="ts">
import { openCsvText } from '../../../api/csvExport'
import { workspaceBlob } from '../../../api/workspaceDownload'
import NumericVariable from '../../../components/NumericVariable.vue'
import ScientificInput from '../../../components/ScientificInput.vue'
import { computed, ref, watch, shallowRef } from 'vue'
import { useAnalysisContext } from '../composables/useAnalysisContext'
import CalculationPanel from '../components/CalculationPanel.vue'
import PlotView from '../../../components/PlotView.vue'
import type { Figure } from '../../../api/types'
import { useViewState } from '../../../api/viewState'
const { store, info, refreshAnalysis } = useAnalysisContext()
const kind = ref('target_correlations'),
  target = ref(''),
  y = ref(''),
  layer = ref<string | null>(null)
const method = ref('pearson'),
  zeros = ref(true),
  replicate = ref(''),
  permutations = ref(0),
  seed = ref(42)
const groupKey = ref(''),
  groups = ref<string[]>([]),
  detection = ref(0),
  intensity = ref(0),
  setKind = ref('auto'),
  annotation = ref('')
const entity = ref('feature')
const composition = ref('none')
const style = ref('scatter')
const xMargin = ref('none')
const yMargin = ref('none')
const bins = ref(35)
const kdeBandwidth = ref(1)
const contourBandwidth = ref(1.2)
const contourLevels = ref(8)
const contourCutoff = ref(7)
const contourFill = ref(true)
const showPoints = ref(true)
const associationGroup = ref('')
const associationGroups = ref<string[]>([])
watch(
  () => [store.project?.path, store.project?.dataset?.id],
  () => {
    target.value = ''
    y.value = ''
    layer.value = null
    replicate.value = ''
    groupKey.value = ''
    groups.value = []
    annotation.value = ''
    associationGroup.value = ''
    associationGroups.value = []
    figure.value = undefined
  },
)
watch(info, (current) => {
  if (!current) return
  if (layer.value && !current.layers.includes(layer.value)) layer.value = null
  if (replicate.value && !(replicate.value in current.observations)) replicate.value = ''
  if (groupKey.value && !(groupKey.value in current.observations)) groupKey.value = ''
  if (associationGroup.value && !(associationGroup.value in current.observations)) {
    associationGroup.value = ''
    associationGroups.value = []
  }
  if (annotation.value && !(current.feature_columns ?? []).includes(annotation.value))
    annotation.value = ''
})
const availableGroups = computed(() =>
  (info.value?.observations[associationGroup.value] ?? []).filter((value) => value.trim()),
)
const series = computed(() =>
  associationGroups.value.filter((value) => availableGroups.value.includes(value)),
)
const figure = shallowRef<Figure>()
const grouping = computed(() => {
  if (groupKey.value && info.value?.observations[groupKey.value]) return groupKey.value
  return (
    ['sample_id', 'sample', 'group', 'source_file'].find((key) =>
      info.value?.observations[key]?.some((value) => value.trim()),
    ) ?? ''
  )
})
const choices = computed(() =>
  (info.value?.observations[grouping.value] ?? []).filter((value) => value.trim()),
)
const chosen = computed(() => groups.value.filter((group) => choices.value.includes(group)))
function changeGrouping(event: Event) {
  groupKey.value = (event.target as HTMLSelectElement).value
  groups.value = []
}
const format = computed(() =>
  setKind.value === 'auto' ? (chosen.value.length <= 3 ? 'venn' : 'upset') : setKind.value,
)
const validAssociationDensity = computed(() => {
  const activeStyle = associationGroup.value ? 'scatter' : style.value
  if (
    activeStyle === 'hexbin' &&
    (typeof bins.value !== 'number' ||
      !Number.isInteger(bins.value) ||
      bins.value < 8 ||
      bins.value > 100)
  )
    return false
  if (
    (xMargin.value === 'kde' || yMargin.value === 'kde') &&
    (typeof kdeBandwidth.value !== 'number' ||
      !Number.isFinite(kdeBandwidth.value) ||
      kdeBandwidth.value < 0.1 ||
      kdeBandwidth.value > 5)
  )
    return false
  if (activeStyle === 'contour') {
    if (
      typeof contourBandwidth.value !== 'number' ||
      !Number.isFinite(contourBandwidth.value) ||
      contourBandwidth.value < 0.2 ||
      contourBandwidth.value > 8
    )
      return false
    if (
      typeof contourLevels.value !== 'number' ||
      !Number.isInteger(contourLevels.value) ||
      contourLevels.value < 2 ||
      contourLevels.value > 24
    )
      return false
    if (
      typeof contourCutoff.value !== 'number' ||
      !Number.isFinite(contourCutoff.value) ||
      contourCutoff.value < 1 ||
      contourCutoff.value > 60
    )
      return false
  }
  return true
})
const canDraw = computed(() =>
  kind.value === 'set_comparison'
    ? chosen.value.length >= 2 && (format.value !== 'venn' || chosen.value.length <= 3)
    : !!target.value &&
      (kind.value !== 'association' ||
        (!!y.value &&
          y.value !== target.value &&
          validAssociationDensity.value &&
          (!associationGroup.value || series.value.length >= 2))),
)
const meta = computed(
  () =>
    figure.value?.layout.meta as
      | {
          association?: {
            n: number
            method: string
            correlation: number
            slope: number
            intercept: number
            r2: number
            unit: string
          }
          association_groups?: {
            series: string
            n: number
            correlation: number
            r2: number
          }[]
          set_counts?: {
            union: number
            intersection: number
            groups: { id: string; name: string; total: number; unique: number }[]
          }
          export_tables?: Record<string, string>
        }
      | undefined,
)
const sampleName = (key: string) =>
  grouping.value === 'sample_id' ? (info.value?.sample_labels?.[key] ?? key) : key
function exportTable(key: string) {
  const source = figure.value
  const text = meta.value?.export_tables?.[key]
  const workspace = store.current?.workspace_id
  if (!source || !workspace || text === undefined) return
  const project = store.project?.path
  const isCurrent = () =>
    figure.value === source &&
    store.current?.workspace_id === workspace &&
    store.project?.path === project
  const metadata = source.layout.meta as Record<string, unknown>
  openCsvText(key + '.csv', text, isCurrent, () =>
    workspaceBlob('/figures/check', {
      workspace,
      isCurrent,
      method: 'POST',
      body: {
        metadata: {
          dataset_token: metadata.dataset_token,
          candidate_annotation_version: metadata.candidate_annotation_version,
          parameters: metadata.parameters,
        },
      },
    }),
  )
}
const number = (value: number) => (Number.isFinite(value) ? value.toPrecision(5) : '—')
const notes = computed(
  () => (figure.value?.layout.meta as { notes?: string[] } | undefined)?.notes ?? [],
)
watch(
  () => [
    store.current?.workspace_id,
    store.project?.path,
    store.project?.dataset?.id,
    store.project?.dataset?.revision,
  ],
  () => {
    figure.value = undefined
  },
)
watch(
  () => info.value?.figures,
  (values) => {
    if (values && !values.includes(kind.value)) figure.value = undefined
  },
)
function options() {
  if (kind.value === 'target_correlations')
    return {
      target: target.value,
      layer: layer.value,
      method: method.value,
      include_zeros: zeros.value,
    }
  if (kind.value === 'association')
    return {
      x: target.value,
      y: y.value,
      method: method.value,
      layer: layer.value,
      replicate_key: replicate.value || null,
      permutations: replicate.value ? permutations.value : 0,
      seed: seed.value,
      include_zeros: zeros.value,
      style: associationGroup.value ? 'scatter' : style.value,
      x_margin: xMargin.value,
      y_margin: yMargin.value,
      bins:
        typeof bins.value === 'number' &&
        Number.isInteger(bins.value) &&
        bins.value >= 8 &&
        bins.value <= 100
          ? bins.value
          : 28,
      kde_bandwidth:
        typeof kdeBandwidth.value === 'number' &&
        Number.isFinite(kdeBandwidth.value) &&
        kdeBandwidth.value >= 0.1 &&
        kdeBandwidth.value <= 5
          ? kdeBandwidth.value
          : 1,
      contour_bandwidth:
        typeof contourBandwidth.value === 'number' &&
        Number.isFinite(contourBandwidth.value) &&
        contourBandwidth.value >= 0.2 &&
        contourBandwidth.value <= 8
          ? contourBandwidth.value
          : 1,
      contour_levels:
        typeof contourLevels.value === 'number' &&
        Number.isInteger(contourLevels.value) &&
        contourLevels.value >= 2 &&
        contourLevels.value <= 24
          ? contourLevels.value
          : 8,
      contour_cutoff:
        typeof contourCutoff.value === 'number' &&
        Number.isFinite(contourCutoff.value) &&
        contourCutoff.value >= 1 &&
        contourCutoff.value <= 60
          ? contourCutoff.value / 100
          : 0.07,
      contour_fill: contourFill.value,
      show_points: showPoints.value,
      group_key: associationGroup.value || null,
      groups: series.value,
    }
  return {
    entity: entity.value,
    group_key: grouping.value,
    groups: chosen.value,
    layer: layer.value,
    detection_rate: detection.value,
    intensity_threshold: intensity.value,
    kind: format.value,
    annotation_key: annotation.value || null,
    composition: composition.value !== 'none',
    composition_fraction: composition.value === 'fraction',
  }
}
async function draw(saved = false) {
  await store.analysisTransaction(async (api) => {
    const value = saved
      ? await api.read<Figure>(`/analysis/figures/${kind.value}`)
      : await api.command<Figure>('/analysis/plot', { kind: kind.value, options: options() })
    if (value && api.isCurrent?.() !== false) {
      figure.value = value
      await refreshAnalysis(api)
    }
  })
}
useViewState('exploration', {
  kind,
  entity,
  target,
  y,
  layer,
  method,
  zeros,
  replicate,
  permutations,
  seed,
  groupKey,
  groupsSelected: groups,
  detection,
  intensity,
  setKind,
  annotation,
  composition,
  style,
  xMargin,
  yMargin,
  bins,
  kdeBandwidth,
  contourBandwidth,
  contourLevels,
  contourCutoff,
  contourFill,
  showPoints,
  associationGroup,
  associationGroups,
})
</script>
<template>
  <div class="card exploration analysis-module-split">
    <CalculationPanel :has-result="!!figure">
      <h2>相关性与集合比较</h2>
      <div class="field-grid">
        <label
          >分析方式
          <select v-model="kind" :disabled="store.busy" @change="figure = undefined">
            <option value="target_correlations">目标变量与全部特征的相关性</option>
            <option value="association">双变量相关与线性回归</option>
            <option value="set_comparison">特征集合比较</option>
          </select>
        </label>
        <label
          >强度层
          <select v-model="layer" :disabled="store.busy">
            <option :value="null">当前矩阵</option>
            <option v-for="name in info?.layers ?? []" :key="name" :value="name">{{ name }}</option>
          </select>
        </label>
      </div>
      <template v-if="kind !== 'set_comparison'">
        <div class="field-grid">
          <NumericVariable
            v-model="target"
            :label="kind === 'association' ? '横轴变量' : '目标变量'"
            :disabled="store.busy"
          />
          <NumericVariable
            v-if="kind === 'association'"
            v-model="y"
            label="纵轴变量"
            :disabled="store.busy"
          />
          <label
            >零值处理
            <select v-model="zeros" :disabled="store.busy">
              <option :value="true">保留零值</option>
              <option :value="false">排除任一变量为零的观测</option>
            </select>
          </label>
          <label
            >相关方法
            <select v-model="method" :disabled="store.busy">
              <option value="pearson">Pearson</option>
              <option value="spearman">Spearman</option>
              <option value="kendall">Kendall</option>
            </select>
          </label>
        </div>
        <details v-if="kind === 'association'">
          <summary>独立重复与置换检验</summary>
          <div class="field-grid">
            <label
              >独立重复单位<select v-model="replicate" :disabled="store.busy">
                <option value="">按观测描述</option>
                <option v-for="(_, key) in info?.observations" :key="key" :value="key">
                  {{ key }}
                </option>
              </select></label
            >
            <label
              ><span v-if="replicate"
                >有效来源 {{ info?.observation_summary?.[replicate]?.count }} · 缺失
                {{ info?.observation_summary?.[replicate]?.missing }}</span
              >置换次数（0 为关闭）
              <input
                v-model.number="permutations"
                type="number"
                min="0"
                max="10000"
                :disabled="store.busy || !replicate"
              />
            </label>
            <label
              >随机种子
              <input v-model.number="seed" type="number" min="0" :disabled="store.busy" />
            </label>
          </div>
          <p class="muted">
            选择真实独立重复列后，先计算每个重复的均值，再按所选置换次数检验 Pearson 相关性。
          </p>
        </details>
        <details v-if="kind === 'association'">
          <summary>点密度、边缘分布与分组</summary>
          <fieldset class="field-grid" :disabled="store.busy">
            <label
              >图形<select v-model="style" aria-label="关联图形" :disabled="!!associationGroup">
                <option value="scatter">散点</option>
                <option value="hexbin">六边形密度</option>
                <option value="contour">密度等高线</option>
              </select></label
            >
            <label
              >横轴边缘<select v-model="xMargin">
                <option value="none">隐藏</option>
                <option value="histogram">直方图</option>
                <option value="kde">核密度</option>
              </select></label
            >
            <label
              >纵轴边缘<select v-model="yMargin">
                <option value="none">隐藏</option>
                <option value="histogram">直方图</option>
                <option value="kde">核密度</option>
              </select></label
            >
            <label
              v-if="
                (!associationGroup && style !== 'scatter') ||
                xMargin === 'histogram' ||
                yMargin === 'histogram'
              "
            >
              网格或分箱数<input v-model.number="bins" type="number" min="8" max="100" />
            </label>
            <label v-if="xMargin === 'kde' || yMargin === 'kde'">
              核密度带宽倍率<input
                v-model.number="kdeBandwidth"
                type="number"
                min="0.1"
                max="5"
                step="0.1"
              />
            </label>
            <template v-if="!associationGroup && style === 'contour'">
              <label
                >等高线带宽<input
                  v-model.number="contourBandwidth"
                  type="number"
                  min="0.2"
                  max="8"
                  step="0.1"
              /></label>
              <label
                >等高线层数<input v-model.number="contourLevels" type="number" min="2" max="24"
              /></label>
              <label
                >最低相对密度（%）<input
                  v-model.number="contourCutoff"
                  type="number"
                  min="1"
                  max="60"
              /></label>
              <label class="inline-check"
                ><input v-model="contourFill" type="checkbox" />填充等高线</label
              >
              <label class="inline-check"
                ><input v-model="showPoints" type="checkbox" />叠加散点</label
              >
            </template>
            <label
              >散点分组<select v-model="associationGroup" @change="associationGroups = []">
                <option value="">不分组</option>
                <option v-for="(_, key) in info?.observations" :key="key" :value="key">
                  {{ key }}
                </option>
              </select></label
            >
          </fieldset>
          <fieldset v-if="associationGroup" class="sample-sets" :disabled="store.busy">
            <legend>选择 2–12 个分组</legend>
            <label v-for="group in availableGroups" :key="group" class="inline-check">
              <input
                v-model="associationGroups"
                type="checkbox"
                :value="group"
                :disabled="series.length >= 12 && !series.includes(group)"
              />
              {{ group }}
            </label>
          </fieldset>
        </details>
      </template>
      <template v-else>
        <div class="field-grid">
          <label
            >集合对象<select v-model="entity" :disabled="store.busy">
              <option value="feature">稳定特征</option>
              <option value="candidate">当前有效版本的候选身份</option>
            </select></label
          >
          <label
            >分组列<select :value="grouping" :disabled="store.busy" @change="changeGrouping">
              <option v-for="(_, key) in info?.observations" :key="key" :value="key">
                {{ key === 'sample_id' ? '样本（稳定编号）' : key }}
              </option>
            </select></label
          >
          <label
            >检出强度下限<ScientificInput
              :model-value="intensity"
              @update:model-value="intensity = $event ?? 0"
              scientific
              :disabled="store.busy"
          /></label>
          <label
            >组内最低检出比例
            <input
              v-model.number="detection"
              type="number"
              min="0"
              max="1"
              step="0.01"
              :disabled="store.busy"
            />
          </label>
          <label
            >图形
            <select v-model="setKind" :disabled="store.busy">
              <option value="auto">自动选择 Venn／UpSet</option>
              <option value="venn" :disabled="chosen.length > 3">Venn（2–3 组）</option>
              <option value="upset">UpSet</option>
            </select>
          </label>
          <label
            >特征表的注释标签
            <select v-model="annotation" :disabled="store.busy">
              <option value="">稳定特征编号</option>
              <option v-for="key in info?.feature_columns" :key="key" :value="key">
                {{ key }}
              </option>
            </select>
          </label>
          <label
            >分组类别组成<select v-model="composition" :disabled="store.busy">
              <option value="none">显示集合交集</option>
              <option value="count">按类别显示数量</option>
              <option value="fraction">按类别显示比例</option>
            </select></label
          >
        </div>
        <fieldset class="sample-sets" :disabled="store.busy">
          <legend>参与比较的样本或组（{{ chosen.length }} / 20）</legend>
          <label v-for="group in choices" :key="group" class="inline-check">
            <input
              v-model="groups"
              type="checkbox"
              :value="group"
              :disabled="chosen.length >= 20 && !chosen.includes(group)"
            />
            {{ sampleName(group) }}
          </label>
        </fieldset>
        <p v-if="chosen.length < 2" class="muted">请选择至少两个样本或组。</p>
        <p v-else-if="chosen.length > 3 && format === 'venn'" class="muted">
          当前样本数可用 UpSet 展示。
        </p>
      </template>
      <div class="actions">
        <button class="primary" :disabled="store.busy || !canDraw" @click="draw()">
          计算并绘图
        </button>
        <button
          v-if="info?.figures.includes(kind)"
          class="preview"
          :disabled="store.busy"
          @click="draw(true)"
        >
          读取已保存图形
        </button>
      </div>
    </CalculationPanel>
    <div class="analysis-visualization">
      <div v-if="meta?.association_groups?.length" class="actions association-summary">
        <span v-for="group in meta.association_groups" :key="group.series">
          {{ group.series }} · n={{ group.n }} · {{ number(group.correlation) }}
        </span>
        <button
          v-if="meta.export_tables?.statistics"
          class="download"
          :disabled="store.busy"
          @click="exportTable('statistics')"
        >
          分组回归统计 CSV 导出
        </button>
      </div>
      <div v-if="meta?.association" class="actions association-summary">
        <span
          >有效数 <strong>{{ meta.association.n }}</strong></span
        >
        <span
          >{{ meta.association.method }}
          <strong>{{ number(meta.association.correlation) }}</strong></span
        >
        <span
          >OLS 斜率 <strong>{{ number(meta.association.slope) }}</strong></span
        >
        <span
          >截距 <strong>{{ number(meta.association.intercept) }}</strong></span
        >
        <span
          >R² <strong>{{ number(meta.association.r2) }}</strong></span
        >
        <button
          v-if="meta.export_tables?.statistics"
          class="download"
          :disabled="store.busy"
          @click="exportTable('statistics')"
        >
          回归统计 CSV 导出
        </button>
      </div>
      <div v-if="meta?.set_counts" class="set-summary">
        <div class="actions">
          <span
            >并集 <strong>{{ meta.set_counts.union }}</strong></span
          >
          <span
            >所有所选项共有 <strong>{{ meta.set_counts.intersection }}</strong></span
          >
          <button class="download" :disabled="store.busy" @click="exportTable('membership')">
            集合成员 CSV 导出
          </button>
          <button class="download" :disabled="store.busy" @click="exportTable('intersections')">
            交集计数 CSV 导出
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>样本或组</th>
              <th>检出数</th>
              <th>独有数</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in meta.set_counts.groups" :key="item.id">
              <td>{{ item.name }}</td>
              <td>{{ item.total }}</td>
              <td>{{ item.unique }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-for="note in notes" :key="note" class="muted">{{ note }}</p>
      <PlotView v-if="figure" :key="kind" :figure="figure" :name="kind" />
    </div>
  </div>
</template>

<style scoped>
.exploration :deep(.field-grid),
.exploration :deep(details) {
  margin-bottom: 10px;
}
.sample-sets {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  max-height: 140px;
  overflow: auto;
  padding: 6px 10px;
  margin: 8px 0;
  border: 1px solid #dbe4ed;
}
.set-summary table {
  width: auto;
  min-width: 45%;
}
.association-summary span,
.set-summary .actions > span {
  padding: 3px 8px;
  background: #f0f5f8;
  border-radius: 4px;
}
</style>
