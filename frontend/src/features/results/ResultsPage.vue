<script setup lang="ts">
import SavedItems from '../../components/SavedItems.vue'
import { displayName } from '../../help/labels'
import { ref, watch, computed } from 'vue'
import { useWorkspace } from '../../stores/workspace'
import type { AnalysisInfo, Figure } from '../../api/types'
import { resultDownloads, resultTitles } from '../analysis/results'
import ProjectArtifacts from '../../components/ProjectArtifacts.vue'
import SaveExplanation from '../../components/SaveExplanation.vue'
import PlotView from '../../components/PlotView.vue'
import MethodReport from '../methods/MethodReport.vue'
import SavedTimeResults from './SavedTimeResults.vue'
import { useReadScope } from '../../api/readScope'
const store = useWorkspace(),
  info = ref<AnalysisInfo>()
const root = ref('项目结果'),
  directory = ref('.'),
  filename = ref(''),
  downloadName = ref(''),
  embedding = ref(''),
  kind = ref('matrix'),
  exported = ref('')
watch(root, (value) => {
  directory.value =
    value === '项目结果' && store.project ? `${store.project.path.split('/').at(-1)}/exports` : '.'
})
const figureKey = ref(''),
  figure = ref<Figure>()
const methodReport = ref('')
const context = () => [
  store.current?.workspace_id,
  store.project?.path,
  store.project?.dataset?.id,
  store.project?.dataset?.revision,
]
const infoScope = useReadScope(context, () => void refresh())
const figureScope = useReadScope(() => [context(), figureKey.value])
watch(
  figureKey,
  () => {
    figure.value = undefined
  },
  { flush: 'sync' },
)
const artifactRefs = computed(
  () => store.project?.manifest.artifacts as Record<string, string> | undefined,
)
const quantitative = computed(
  () => !!store.project?.dataset?.cells && store.project.dataset.quantitation_available !== false,
)
const defaults: Record<string, string> = {
  matrix: 'matrix.csv',
  embedding: 'embedding.csv',
  qc: 'cell_qc.csv',
  quality_pdf: 'current_qc.pdf',
  report_zip: 'current_analysis_report.zip',
  history: 'history.csv',
  ...resultDownloads,
  snapshot: 'snapshot.h5ad',
}
type ChecklistItem = {
  key: string
  label: string
  format: string
  group: string
}
const resultOwners: Record<string, string> = {
  network: 'network',
  supervised: 'supervised',
  shap: 'supervised',
}
const checklistGroups = computed(() => {
  const groups: { title: string; items: ChecklistItem[] }[] = []
  if (quantitative.value) {
    groups.push({
      title: '数据与处理记录',
      items: [
        {
          key: 'matrix',
          label: '当前定量矩阵（MetaboAnalyst 格式）',
          format: 'CSV',
          group: 'data',
        },
        { key: 'embedding', label: '嵌入坐标', format: 'CSV', group: 'data' },
        { key: 'qc', label: '细胞 QC 指标', format: 'CSV', group: 'data' },
        { key: 'history', label: '处理历史记录', format: 'CSV', group: 'data' },
      ],
    })
    groups.push({
      title: '质控与分析报告',
      items: [
        { key: 'quality_pdf', label: '当前数据 QC 摘要', format: 'PDF', group: 'report' },
        {
          key: 'report_zip',
          label: '完整分析报告包（含 PDF 与完整表）',
          format: 'ZIP',
          group: 'report',
        },
      ],
    })
    const analysisItems: ChecklistItem[] = Object.entries(resultTitles)
      .filter(([key]) => {
        const owner = resultOwners[key]
        return !owner || store.configuration?.enabled_plugins.includes(owner)
      })
      .map(([key, title]) => ({
        key,
        label: title,
        format: key === 'supervised' ? 'JSON' : 'CSV',
        group: 'analysis',
      }))
    if (analysisItems.length) {
      groups.push({ title: '统计分析结果', items: analysisItems })
    }
  }
  groups.push({
    title: '项目快照',
    items: [{ key: 'snapshot', label: '上次保存快照', format: 'H5AD', group: 'snapshot' }],
  })
  return groups
})
function itemReason(itemKey: string): string {
  if (itemKey === 'matrix' && info.value?.csv_group_ready === false)
    return '分组不完整，请在数据编辑中补齐，或在预处理页指定 CSV 标签'
  if (itemKey === 'embedding' && !info.value?.embeddings.includes(embedding.value))
    return '暂无可用嵌入坐标，请先运行降维'
  if (itemKey === 'snapshot' && !artifactRefs.value?.current)
    return '尚无已保存的数据快照，请先保存项目'
  if (['quality_pdf', 'report_zip'].includes(itemKey) && !info.value?.token)
    return '当前数据状态尚未读取成功，请刷新状态后重试'
  if (itemKey in resultTitles && !info.value?.results.includes(itemKey))
    return '尚未计算或已失效，请重新计算'
  return ''
}
function triggerDownload(itemKey: string) {
  const targetName =
    downloadName.value.trim() && kind.value === itemKey
      ? downloadName.value.trim()
      : (defaults[itemKey] ?? 'result.csv')
  const extra =
    itemKey === 'embedding'
      ? embedding.value
      : ['quality_pdf', 'report_zip'].includes(itemKey)
        ? JSON.stringify(info.value?.token)
        : ''
  void store.download(itemKey, targetName, extra)
}
async function refresh() {
  const accept = infoScope.begin()
  figureScope.invalidate()
  info.value = undefined
  figure.value = undefined
  exported.value = ''
  if (!store.project) return
  root.value = '项目结果'
  directory.value = `${store.project.path.split('/').at(-1)}/exports`
  const time = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
    .format(new Date())
    .replace(/[-: ]/g, '')
  filename.value = `${store.project.manifest.name.replace(/[^\p{L}\p{N}_-]/gu, '_')}_${time}.h5ad`
  if (quantitative.value) {
    const value = await store.read<AnalysisInfo>('/analysis', undefined, accept)
    if (!accept()) return
    info.value = value
    embedding.value = value?.embeddings[0] ?? ''
    figureKey.value = value?.figures[0] ?? ''
    methodReport.value = value?.method_reports[0]?.id ?? ''
  }
}
watch(
  [
    () => store.project?.path,
    () => store.project?.dataset?.id,
    () => store.project?.dataset?.revision,
  ],
  () => void refresh(),
  { immediate: true },
)
async function showFigure() {
  if (!figureKey.value) return
  const key = figureKey.value
  const accept = figureScope.begin()
  const value = await store.read<Figure>(
    `/analysis/figures/${encodeURIComponent(key)}`,
    undefined,
    accept,
  )
  if (accept() && value) figure.value = value
}
watch(kind, () => (downloadName.value = defaults[kind.value] ?? 'result.csv'), { immediate: true })
async function exportH5ad() {
  const result = await store.command<{ path: string }>('/results/export', {
    root: root.value,
    directory: directory.value,
    filename: filename.value,
  })
  if (result) {
    exported.value = result.path
    store.notice = '当前数据已单独导出。项目快照仍由“保存项目”更新。'
  }
}
</script>
<template>
  <section v-if="store.project" class="results-page">
    <div class="page-title">
      <h1>结果与保存</h1>
    </div>
    <div class="card result-save-panel">
      <div class="section-heading">
        <div>
          <h2>保存当前项目</h2>
          <p>保存完整工作区，供下次继续处理或打开报告。</p>
        </div>
        <button
          class="save"
          :disabled="store.busy"
          @click="store.mutate('/project/save', {}, 'POST', '项目快照已保存。')"
        >
          保存项目
        </button>
      </div>
      <SaveExplanation />
      <ProjectArtifacts scope="snapshots" :refresh-key="store.project.manifest.revision" />
    </div>
    <div v-if="store.project.dataset" class="card">
      <h2>下载与独立导出</h2>
      <p v-if="!quantitative" class="muted">
        当前仅有特征表。可保存项目、下载已保存快照或导出特征数据 H5AD。
      </p>
      <div class="result-export-grid">
        <section aria-label="下载到本机">
          <h3>下载清单（本机导出）</h3>
          <div class="download-checklist">
            <div v-for="group in checklistGroups" :key="group.title" class="download-group">
              <h4>{{ group.title }}</h4>
              <div
                v-for="item in group.items"
                :key="item.key"
                class="download-row"
                :class="{ disabled: !!itemReason(item.key) }"
              >
                <div class="download-meta">
                  <span class="download-title"
                    >{{ item.label
                    }}<small v-if="item.key === 'matrix'"> · Label 取自分析分组</small></span
                  >
                  <span class="status-badge">{{ item.format }}</span>
                  <select
                    v-if="item.key === 'embedding' && info?.embeddings.length"
                    v-model="embedding"
                    aria-label="嵌入键"
                    class="download-inline-select"
                    :disabled="store.busy"
                  >
                    <option v-for="v in info.embeddings" :key="v" :value="v">
                      {{ displayName(v) }}
                    </option>
                  </select>
                </div>
                <div class="download-action">
                  <span v-if="itemReason(item.key)" class="muted download-reason">{{
                    itemReason(item.key)
                  }}</span>
                  <span v-else class="status-badge ready">就绪</span>
                  <button
                    class="download"
                    :disabled="store.busy || !!itemReason(item.key)"
                    :title="itemReason(item.key)"
                    :aria-label="`下载 ${item.label}`"
                    @click="triggerDownload(item.key)"
                  >
                    下载
                  </button>
                </div>
              </div>
            </div>
          </div>
          <p v-if="quantitative" class="muted">
            下载保留完整精度；已失效或未保存的项需先计算或保存项目。
          </p>
        </section>
        <section aria-label="导出到服务器">
          <h3>导出到服务器 · 独立 H5AD</h3>
          <div class="field-grid">
            <label
              ><FieldLabel name="保存存储" /><select
                aria-label="保存存储"
                v-model="root"
                :disabled="store.busy"
              >
                <option v-for="r in store.configuration?.results" :key="r.label">
                  {{ r.label }}
                </option>
              </select></label
            ><label
              ><FieldLabel name="保存目录" /><input
                aria-label="保存目录"
                v-model="directory"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="H5AD 文件名" /><input
                aria-label="H5AD 文件名"
                v-model="filename"
                :disabled="store.busy"
            /></label>
          </div>
          <p class="path">
            目标：{{ store.configuration?.results.find((r) => r.label === root)?.path }} /
            {{ directory }} / {{ filename }}
          </p>
          <button class="save" :disabled="store.busy || !filename" @click="exportH5ad">
            导出当前 H5AD（不覆盖）
          </button>
          <p v-if="exported" role="status">已写入服务器：{{ exported }}；项目快照未更新。</p>
          <ProjectArtifacts scope="exports" :refresh-key="exported" />
          <p class="page-note">
            独立 H5AD
            保留当前轴上的历史层、嵌入和报告；完整恢复起点由项目快照保存。导出不替代保存项目。
          </p>
        </section>
      </div>
      <SavedTimeResults v-if="quantitative" />
      <details v-if="info?.method_reports.length" class="card">
        <summary>插件方法报告</summary>
        <label class="field">
          <FieldLabel name="已生成报告" />
          <select v-model="methodReport" aria-label="插件方法报告">
            <option v-for="item in info.method_reports" :key="item.identity" :value="item.id">
              {{ item.label }}
            </option>
          </select>
        </label>
        <MethodReport v-if="methodReport" :report-id="methodReport" />
      </details>
      <template v-if="info?.figures.length">
        <h3>项目图形</h3>
        <div class="field-grid">
          <label
            ><FieldLabel name="已保存图形" /><select
              aria-label="已保存图形"
              v-model="figureKey"
              :disabled="store.busy"
              @change="figure = undefined"
            >
              <option v-for="key in info.figures" :key="key">{{ key }}</option>
            </select></label
          >
        </div>
        <div class="actions">
          <button class="preview" :disabled="store.busy || !figureKey" @click="showFigure">
            查看图形</button
          ><button
            class="save"
            :disabled="store.busy || !figureKey"
            @click="store.download('figure', `${figureKey}.json`, figureKey)"
          >
            下载图形 JSON
          </button>
        </div>
        <PlotView v-if="figure" :key="figureKey" :figure="figure" :name="figureKey" />
      </template>
    </div>
    <details class="card">
      <summary>项目快照详情</summary>
      <dl class="detail-list">
        <div>
          <dt>项目目录</dt>
          <dd>{{ store.project.path }}</dd>
        </div>
        <div>
          <dt>已保存修订</dt>
          <dd>r{{ store.project.manifest.revision }}</dd>
        </div>
        <div>
          <dt>当前数据</dt>
          <dd>
            {{
              quantitative && store.project.dataset
                ? `${store.project.dataset.cells} 细胞 × ${store.project.dataset.features} 特征`
                : store.project.dataset
                  ? `${store.project.dataset.features} 个特征 · 独立特征表`
                  : '尚未建立当前数据集'
            }}
          </dd>
        </div>
        <template v-if="store.project.manifest.artifacts">
          <div
            v-for="(label, key) in {
              current: '当前已保存结果',
              baseline: '完整恢复起点',
              views: '图形与视图设置',
            }"
            :key="key"
          >
            <dt>{{ label }}</dt>
            <dd>
              {{ artifactRefs?.[key]?.split('/').at(-1) || '暂无' }}
              <HelpTip
                :label="label"
                :text="`${store.project.path}/${artifactRefs?.[key] ?? ''}`"
              />
            </dd>
          </div>
        </template>
      </dl>
      <p class="page-note">
        快照包含当前数据、完整预处理起点及只读报告和图形。原始文件只引用；可执行模型不序列化。
      </p>
    </details>
    <details class="card">
      <summary>H5AD 保留与管理</summary>
      <p>
        保存项目会写入当前数据和完整恢复起点；重复保存保留旧快照。提取和细胞预览也会产生
        H5AD，独立导出则产生一份单独矩阵。
      </p>
      <p class="page-note">
        完整继续分析请打开项目；导入 H5AD
        只读取所选矩阵。内部文件默认收起，当前引用和活动任务产物受保护；旧快照按删除计划手动移入回收区，回收区清空后才释放空间。
      </p>
    </details>
  </section>
  <div v-else class="card empty-state">
    <h1>还没有打开项目</h1>
    <RouterLink to="/projects" class="button primary">前往项目首页 →</RouterLink>
  </div>
  <SavedItems />
</template>

<style scoped>
.result-save-panel > .section-heading {
  align-items: center;
  margin-bottom: 0;
}
.result-save-panel > .section-heading h2 {
  margin-bottom: 4px;
}
.result-export-grid > section {
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--control-radius);
  background: var(--panel-soft);
}
.result-export-grid > section > h3 {
  margin: 0 0 10px;
}
.download-checklist {
  display: grid;
  gap: 10px;
  margin-bottom: 8px;
}
.download-group h4 {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--muted);
}
.download-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: var(--control-radius);
  background: var(--panel);
  margin-bottom: 4px;
}
.download-row.disabled {
  opacity: 0.72;
}
.download-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-wrap: wrap;
}
.download-title {
  font-weight: 500;
}
.download-inline-select {
  width: auto;
  min-width: 110px;
  padding: 2px 6px;
}
.download-action {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.download-reason {
  font-size: 11px;
}
.status-badge.ready {
  background: #e6f4ea;
  color: #137333;
}
</style>
