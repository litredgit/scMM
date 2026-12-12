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
const tableExport = computed(
  () => defaults[kind.value]?.endsWith('.csv') || kind.value === 'report_zip',
)
const available = computed(() =>
  quantitative.value
    ? [
        { value: 'matrix', label: '当前矩阵 CSV' },
        { value: 'embedding', label: '嵌入坐标 CSV' },
        { value: 'qc', label: '细胞 QC CSV' },
        { value: 'history', label: '处理记录 CSV' },
        { value: 'quality_pdf', label: '当前数据 QC PDF' },
        { value: 'report_zip', label: '当前分析报告 ZIP（含 PDF / 完整表）' },
        ...(info.value?.results ?? [])
          .filter((n) => n in defaults)
          .map((n) => ({
            value: n,
            label: `${resultTitles[n as keyof typeof resultTitles]} ${n === 'supervised' ? 'JSON' : 'CSV'}`,
          })),
        { value: 'snapshot', label: '上次保存快照 H5AD' },
      ]
    : [{ value: 'snapshot', label: '上次保存快照 H5AD' }],
)
watch(
  quantitative,
  (value) => {
    kind.value = value ? 'matrix' : 'snapshot'
  },
  { immediate: true },
)
const downloadReason = computed(() => {
  if (kind.value === 'embedding' && !info.value?.embeddings.includes(embedding.value))
    return '暂无可用嵌入坐标，请先运行降维或选择有效嵌入。'
  if (kind.value === 'snapshot' && !artifactRefs.value?.current)
    return '尚无已保存的数据快照，请先保存项目；该下载始终对应上次保存。'
  if (['quality_pdf', 'report_zip'].includes(kind.value) && !info.value?.token)
    return '当前数据状态尚未读取成功，请刷新状态后重试。'
  if (kind.value in resultTitles && !info.value?.results.includes(kind.value))
    return '该分析暂无有效结果，可能尚未计算或已失效；请重新计算。'
  return ''
})
const resultOwners: Record<string, string> = {
  network: 'network',
  supervised: 'supervised',
  shap: 'supervised',
}
const unavailable = computed(() =>
  quantitative.value
    ? Object.entries(resultTitles).filter(([key]) => {
        const owner = resultOwners[key]
        return (
          (!owner || store.configuration?.enabled_plugins.includes(owner)) &&
          !info.value?.results.includes(key)
        )
      })
    : [],
)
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
          <h3>下载到本机</h3>
          <div class="field-grid">
            <label
              ><FieldLabel name="下载内容" /><select
                aria-label="下载内容"
                v-model="kind"
                :disabled="store.busy"
              >
                <option v-for="v in available" :key="v.value" :value="v.value">
                  {{ v.label }}
                </option>
              </select></label
            ><label v-if="kind === 'embedding'"
              ><FieldLabel name="嵌入键" /><select
                aria-label="嵌入键"
                v-model="embedding"
                :disabled="store.busy"
              >
                <option v-for="v in info?.embeddings" :key="v" :value="v">
                  {{ displayName(v) }}
                </option>
              </select></label
            ><label v-if="!tableExport"
              ><FieldLabel name="下载文件名" /><input
                aria-label="下载文件名"
                v-model="downloadName"
                :disabled="store.busy"
            /></label>
          </div>
          <button
            class="save"
            :disabled="store.busy || !!downloadReason"
            @click="
              store.download(
                kind,
                downloadName,
                kind === 'embedding'
                  ? embedding
                  : ['quality_pdf', 'report_zip'].includes(kind)
                    ? JSON.stringify(info?.token)
                    : '',
              )
            "
          >
            {{ tableExport ? 'CSV 导出' : '下载完整结果' }}
          </button>
          <p v-if="downloadReason" class="state-note" role="status">{{ downloadReason }}</p>
          <details v-if="unavailable.length" class="download-reasons">
            <summary>{{ unavailable.length }} 项分析下载尚不可用 · 查看原因</summary>
            <ul>
              <li v-for="[key, title] in unavailable" :key="key">
                {{ title }}：暂无有效结果；先运行相应分析，已失效结果须重算。
              </li>
            </ul>
          </details>
          <p v-if="kind === 'snapshot'" class="state-note">
            上次保存的快照不含未保存修改；下载不会保存当前项目。
          </p>
          <p v-if="kind === 'matrix'" class="muted">
            MetaboAnalyst 格式每行一个{{
              store.project.dataset.observation_kind === 'sample' ? '样本' : '细胞'
            }}，首列 Sample、第二列 Label 来自
            group，其余列为特征强度。请先补齐分组；导出不自动归一化或补值。
          </p>
          <p v-if="['quality_pdf', 'report_zip'].includes(kind)" class="muted">
            报告注明当前矩阵修订和未保存状态，不代替保存项目，不自动分析。 PDF 是分页摘要；ZIP
            保留完整 QC、历史/参数和已有有效分析表，图形使用各图的论文导出入口。
          </p>
          <p v-if="quantitative" class="muted">
            显示格式不降低 CSV
            精度。失效结果不可下载。重载的监督报告只读，SHAP/潜变量需重新训练模型。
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
</style>
