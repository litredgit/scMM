<script setup lang="ts">
import ObservationValues from '../../components/ObservationValues.vue'
import DataViewSelector from '../ions/DataViewSelector.vue'
import CellSpectraPanel from './components/CellSpectraPanel.vue'
import MethodPanel from '../methods/MethodPanel.vue'
import { computed, provide, ref, watch } from 'vue'
import { useAnalysis } from './composables/useAnalysis'
import { analysisKey } from './types'
import { analysisModules } from './registry'
const guidance: Record<string, string> = {
  embedding: '样本整体差异 · 先检查批次和预处理，再按来源或分组着色。降维图不提供显著性检验。',
  clustering: '细胞亚群 · 选择矩阵或已有嵌入，核对稳定性，再用 Marker 描述各簇。',
  differential: '组间差异 · 需要两个有效分组，效应量请选择线性丰度层。',
  supervised: '分类能力 · 按来源划分训练和留出集。全数据预处理或反复调参会高估性能。',
  network: '协同变化 · 先检查共同零值和批次影响。相关性不能确立因果关系。',
  wgcna: '共表达模块 · 核对输入层和性状列，再查看软阈值诊断。',
  time: '连续变化 · 伪时间需指定根点，窗口趋势需核对时间单位和排序。',
  exploration: '变量关系 · 置换前核对独立重复身份和可交换性。',
}
const analysis = useAnalysis()
provide(analysisKey, analysis)
const {
  store,
  info,
  tab,
  legend,
  saveSettings,
  reloadAnalysis,
  invalidated,
  recovery,
  retryPresentation,
} = analysis
const enabledModules = computed(() =>
  analysisModules.filter(
    (entry) => !entry.plugin || store.configuration?.enabled_plugins.includes(entry.plugin),
  ),
)
const moduleGroups = computed(() => [...new Set(enabledModules.value.map((entry) => entry.group))])
const visited = ref(new Set<string>())
const mountedModules = computed(() =>
  enabledModules.value.filter((entry) => visited.value.has(entry.id)),
)
const methodKind = computed(() => {
  if (tab.value === 'embedding') return 'reduction'
  if (tab.value === 'clustering') return 'clustering'
  if (tab.value === 'differential') return 'statistics'
  return undefined
})
watch(
  [tab, enabledModules],
  ([value, entries]) => {
    if (!entries.some((entry) => entry.id === value)) tab.value = 'embedding'
    visited.value.add(tab.value)
  },
  { immediate: true },
)
const names: Record<string, string> = {
  differential: '差异分析',
  markers: 'Marker',
  network: '相关网络',
  supervised: '监督模型',
  shap: 'SHAP',
}
const resultStates = computed(() => {
  const relevant =
    tab.value === 'differential'
      ? ['differential', 'markers']
      : tab.value === 'supervised'
        ? ['supervised', 'shap']
        : tab.value === 'network'
          ? ['network']
          : []
  return relevant.map((name) => ({
    name: names[name],
    state: invalidated.value[name]
      ? '需重算 · 已失效'
      : !info.value?.results.includes(name)
        ? '无结果'
        : info.value.live_results.includes(name)
          ? '有效'
          : '重载只读',
    reason:
      invalidated.value[name] ??
      (!info.value?.results.includes(name)
        ? '设置输入后运行计算。'
        : info.value.live_results.includes(name)
          ? '当前结果可查看及下载。'
          : '已保存报告可查看及下载；模型与 SHAP 扩展需重新训练。'),
  }))
})
</script>
<template>
  <section
    v-if="store.project?.dataset && store.project.dataset.quantitation_available !== false"
    class="analysis-page"
  >
    <div class="page-title">
      <h1>探索与分析</h1>
      <small
        >{{ store.project.dataset.cells }}
        {{ store.project.dataset.observation_kind === 'sample' ? '样本' : '细胞' }} ×
        {{ store.project.dataset.features }} 特征 · {{ guidance[tab] }}</small
      >
      <details v-if="info?.observation_summary?.subject">
        <summary>
          来源 {{ info.observation_summary.subject.count }} · 缺失
          {{ info.observation_summary.subject.missing }}
        </summary>
        <div>各组已填写的不同来源数（需自行核实独立性）</div>
        <span v-for="(n, g) in info.subject_counts" :key="g">{{ g || '未分组' }} {{ n }}　</span>
      </details>
    </div>
    <DataViewSelector />
    <ObservationValues
      v-if="info"
      :info="info"
      @append="
        (key, values) => {
          if (info) info.observations[key] = values
        }
      "
    />
    <nav v-if="info" class="analysis-navigation" aria-label="分析功能">
      <div v-for="group in moduleGroups" :key="group" class="analysis-group">
        <h2 class="analysis-group-name">{{ group }}</h2>
        <div class="actions">
          <button
            v-for="entry in enabledModules.filter((entry) => entry.group === group)"
            :key="entry.id"
            :aria-label="entry.name"
            :class="{ selected: tab === entry.id }"
            :aria-current="tab === entry.id ? 'page' : undefined"
            @click="tab = entry.id"
          >
            {{ entry.name }}
          </button>
        </div>
      </div>
    </nav>
    <div class="analysis-toolbar actions" aria-label="分析视图工具">
      <div>
        <label class="field"
          ><FieldLabel name="图例" /><select aria-label="图例" v-model="legend">
            <option value="right">图右侧</option>
            <option value="top_left">图内左上</option>
            <option value="top_right">图内右上</option>
            <option value="bottom_left">图内左下</option>
            <option value="bottom_right">图内右下</option>
            <option value="hidden">隐藏</option>
          </select></label
        >
      </div>
      <button :disabled="store.busy" @click="saveSettings">应用视图设置</button>
      <button :disabled="store.busy" @click="reloadAnalysis">重新读取分析状态</button>
      <p v-if="store.drafts['分析设置']" class="muted" role="status">
        有未应用的视图设置，保存项目时也会纳入。
      </p>
      <RouterLink
        v-if="!store.project.annotation?.statistics"
        to="/annotation"
        class="analysis-annotation-link"
        >查看特征注释 →</RouterLink
      >
    </div>
    <div v-if="recovery" class="state-note" role="status">
      {{ recovery.message
      }}<button class="preview" :disabled="store.busy" @click="retryPresentation">
        仅重试读取与绘图
      </button>
    </div>
    <div v-for="state in resultStates" :key="state.name" class="result-state" role="status">
      <strong>{{ state.name }} · {{ state.state }}</strong> · {{ state.reason }}
    </div>
    <p v-if="!info" role="status">正在读取当前数据的分析状态…</p>
    <div v-else class="analysis-content">
      <MethodPanel
        v-if="methodKind"
        :key="methodKind"
        :kind="methodKind"
        :info="info"
        :data-scmm-draft-owner="'analysis/method/' + methodKind"
        @completed="reloadAnalysis"
      />
      <div
        v-for="entry in mountedModules"
        v-show="tab === entry.id"
        :key="entry.id"
        :data-scmm-draft-owner="'analysis/' + entry.id"
      >
        <component :is="entry.component" />
      </div>
    </div>
    <div data-scmm-draft-owner="analysis/cell-spectra"><CellSpectraPanel /></div>
  </section>
  <div v-else class="card empty-state">
    <h1>{{ store.project?.dataset ? '当前仅有特征表' : '尚未建立当前数据集' }}</h1>
    <p>统计分析需要定量矩阵及相应元数据。可直接导入外部矩阵，或使用审核纳入的提取结果。</p>
    <DataViewSelector v-if="store.project?.dataset" />
    <RouterLink to="/statistics">选择或导入统计数据 →</RouterLink>
  </div>
</template>
<style scoped>
.analysis-navigation {
  position: static;
  display: flex;
  margin-bottom: 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
}
.analysis-group {
  flex: 1;
  min-width: 0;
  padding: 8px 10px;
}
.analysis-group:first-child {
  flex: 3;
}
.analysis-group + .analysis-group {
  border-left: 1px solid var(--border);
}
.analysis-group-name {
  margin: 0 0 4px;
  color: var(--muted);
  font-size: var(--text-small);
  font-weight: 600;
}
.analysis-group .actions {
  gap: 4px;
  margin: 0;
}
.analysis-navigation button {
  min-height: 29px;
  padding: 4px 8px;
  border-color: #dfe8ed;
  background: var(--panel-soft);
}
.analysis-navigation .selected {
  color: var(--teal);
  border-color: #92c1bb;
  background: #e6f5f2;
  font-weight: 600;
}
.analysis-content {
  min-width: 0;
}
.analysis-toolbar {
  gap: 8px;
  align-items: center;
  background: var(--surface);
  border-radius: var(--radius);
}
.analysis-toolbar p {
  margin: 0;
}
.analysis-annotation-link {
  margin-left: auto;
  color: var(--teal);
}
.analysis-annotation-link:hover {
  text-decoration: underline;
}
.analysis-toolbar .field {
  margin: 0;
}
</style>
