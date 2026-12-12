<script setup lang="ts">
import ExtractionMethods from '../methods/ExtractionMethods.vue'
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ScientificInput from '../../components/ScientificInput.vue'
import MassListInput from '../../components/MassListInput.vue'
import { useRawWorkbench } from './composables/useRawWorkbench'
import CellWindowPlot from '../spectra/CellWindowPlot.vue'
import ProjectArtifacts from '../../components/ProjectArtifacts.vue'
import ProcessingFields from './ProcessingFields.vue'
import ExtractionSelection from './ExtractionSelection.vue'
import SignalDiagnostics from './SignalDiagnostics.vue'
import LockMassQc from './LockMassQc.vue'
const {
  store,
  auth,
  sample,
  opened,
  summary,
  parameters,
  effectiveParameters,
  applicationScope,
  differsFromCurrent,
  unapplied,
  kind,
  ms,
  scan,
  rtMin,
  rtMax,
  mzMin,
  mzMax,
  refs,
  ppm,
  eicMethod,
  fast,
  normalize,
  bins,
  plots,
  job,
  jobNote,
  comparisons,
  cellCount,
  preferences,
  preferencesError,
  preferencesLoading,
  loadPreferences,
  preset,
  presetText,
  strategy,
  mergePpm,
  autoRanges,
  unsupportedParameters,
  samples,
  basic,
  expanded,
  parameterCategory,
  categories,
  category,
  navigateCategory,
  scanCatalog,
  scanTime,
  selectRange,
  selectedRange,
  scanPosition,
  currentPlot,
  seekScan,
  edited,
  open,
  plot,
  apply,
  clearParameters,
  startPreview,
  savePresets,
  exportParameters,
  importParameters,
} = useRawWorkbench()
const detailLabels: Record<string, string> = {
  scan_index: '扫描序号',
  rt_seconds: '保留时间 (s)',
  ms_level: 'MS 级别',
  base_peak_mz: '基峰 m/z',
  base_peak_intensity: '基峰强度',
  tic: '总离子流',
  scan_count: '扫描数',
  cell_count: '细胞数',
}
const route = useRoute()
const signalOnly = ref(false)
const configInput = ref<HTMLInputElement>()
async function loadConfig() {
  const file = configInput.value?.files?.[0]
  if (file) await importParameters(file)
  if (configInput.value) configInput.value.value = ''
}
watch(
  () => [route.path, route.query.sample, route.query.panel, samples.value.length],
  () => {
    if (route.path !== '/raw') return
    const id = route.query.sample
    if (typeof id === 'string' && samples.value.some((item) => item.id === id)) sample.value = id
    if (route.query.panel === 'signal') signalOnly.value = true
  },
  { immediate: true },
)
</script>
<template>
  <section v-if="store.project" class="raw-page">
    <div class="page-title">
      <div>
        <h1>预览</h1>
        <p>检查采集信号，选择实验参考离子，再预览细胞窗口。</p>
      </div>
      <div class="actions" role="group" aria-label="预览布局">
        <button :aria-pressed="!signalOnly" @click="signalOnly = false">参数与信号</button>
        <button :aria-pressed="signalOnly" @click="signalOnly = true">信号全宽</button>
      </div>
    </div>
    <section class="card raw-sample-toolbar" aria-label="原始样本">
      <label class="raw-sample-select">
        <FieldLabel name="当前样本" />
        <select
          :aria-label="signalOnly ? '信号样本' : '当前样本'"
          v-model="sample"
          :disabled="store.busy"
        >
          <option value="" disabled>选择样本</option>
          <option v-for="s in samples" :key="s.id" :value="s.id">
            {{ s.name }}{{ s.parameters ? ' · 样本例外' : '' }}
          </option>
        </select>
      </label>
      <button
        :class="{ primary: opened !== sample }"
        :disabled="!sample || store.busy"
        @click="open"
      >
        {{ signalOnly ? '打开样本信号' : '打开原始文件' }}
      </button>
      <details v-if="summary" class="raw-file-details">
        <summary>
          原始文件详情 · {{ summary.scan_count }} 扫描 ·
          {{ summary.instrument || '仪器未标注' }}
        </summary>
        <dl class="detail-list">
          <div>
            <dt>原始文件</dt>
            <dd>{{ summary.path }}</dd>
          </div>
          <div>
            <dt>扫描 / 仪器</dt>
            <dd>{{ summary.scan_count }} / {{ summary.instrument || '—' }}</dd>
          </div>
          <div>
            <dt>RT / m/z</dt>
            <dd>
              {{ summary.rt_min_seconds }}–{{ summary.rt_max_seconds }} 秒 /
              {{ Number(summary.mz_min).toFixed(4) }}–{{ Number(summary.mz_max).toFixed(4) }}
            </dd>
          </div>
        </dl>
      </details>
    </section>
    <div class="workflow-columns raw-workflow" :class="{ 'signal-only': signalOnly }">
      <div v-show="!signalOnly" class="card raw-parameter-panel">
        <h2>样本预览参数</h2>
        <ExtractionMethods
          v-model="parameters"
          :disabled="store.busy || applicationScope === 'sample'"
          :scope-locked="applicationScope === 'sample'"
          @edited="edited"
        />
        <p v-if="unsupportedParameters" class="alert">
          此项目或样本的提取参数已不受支持。请核对当前 SNR
          参数并应用后重新提取；已保存产物保留原始来源。
        </p>
        <p v-if="preferencesError" class="alert" role="alert">
          {{ preferencesError }}
          <button
            class="preview"
            :disabled="preferencesLoading || store.busy"
            @click="loadPreferences"
          >
            重试读取预设
          </button>
        </p>
        <ProcessingFields
          v-model="parameters"
          :fields="basic"
          :sections="[
            { title: '扫描与质量范围', fields: ['rt_range', 'frame_range', 'mz_min', 'mz_max'] },
            { title: '参考离子', fields: ['ref_mz'] },
            { title: '细胞识别', fields: ['cell_snr', 'cell_min_signal'] },
            { title: '特征保留', fields: ['feature_snr_threshold', 'max_zero_frac'] },
          ]"
          :reference-presets="preferences?.presets"
          @preset-selected="preset = $event"
          :disabled="store.busy"
          @edited="edited"
        />
        <ExtractionSelection
          v-model="parameters"
          :sample="sample"
          :summary="summary"
          @edited="edited"
        />
        <button
          type="button"
          class="parameter-toggle"
          :aria-expanded="expanded"
          aria-controls="extraction-advanced"
          @click="expanded = !expanded"
        >
          {{ expanded ? '收起扩展参数' : '展开全部参数' }}
          <span aria-hidden="true">{{ expanded ? '▴' : '▾' }}</span>
        </button>
        <section
          v-if="expanded"
          id="extraction-advanced"
          class="parameter-advanced"
          aria-label="分类提取参数"
        >
          <div class="parameter-categories" role="tablist" aria-label="参数分类">
            <button
              v-for="item in categories"
              :id="`parameter-tab-${item.key}`"
              :key="item.key"
              type="button"
              role="tab"
              :aria-selected="parameterCategory === item.key"
              :tabindex="parameterCategory === item.key ? 0 : -1"
              @keydown="navigateCategory"
              aria-controls="parameter-category-panel"
              :class="{ selected: parameterCategory === item.key }"
              @click="parameterCategory = item.key"
            >
              {{ item.label }}
            </button>
          </div>
          <div
            id="parameter-category-panel"
            role="tabpanel"
            :aria-labelledby="`parameter-tab-${parameterCategory}`"
          >
            <ProcessingFields
              v-model="parameters"
              :fields="category.fields"
              :disabled="store.busy"
              @edited="edited"
            />
            <div v-if="parameterCategory === 'reference'" class="parameter-controls">
              <label class="parameter-field"
                ><FieldLabel name="auto_ranges" /><select
                  aria-label="auto_ranges"
                  v-model="autoRanges"
                  :disabled="store.busy"
                  @change="edited"
                >
                  <option :value="true">启用自动范围</option>
                  <option :value="false">关闭自动范围</option>
                </select></label
              >
            </div>
            <p v-if="['merge', 'reference'].includes(parameterCategory)" class="muted">
              自动范围、样本合并策略及合并容差为项目级设置；不受仅当前样本的应用范围限制。
            </p>
            <div v-if="parameterCategory === 'merge'" class="parameter-controls">
              <label class="parameter-field"
                ><FieldLabel name="feature_strategy" /><select
                  aria-label="feature_strategy"
                  v-model="strategy"
                  :disabled="store.busy"
                  @change="edited"
                >
                  <option>shared</option>
                  <option>independent</option>
                  <option v-if="store.project?.manifest.feature_list_id" value="list">
                    固定 m/z 清单
                  </option>
                </select></label
              >
              <RouterLink to="/extraction">在提取页管理 m/z 清单</RouterLink>
              <label v-if="strategy === 'independent'" class="parameter-field"
                ><FieldLabel name="feature_merge_ppm" /><input
                  aria-label="feature_merge_ppm"
                  v-model.number="mergePpm"
                  type="number"
                  min="0"
                  step="any"
                  :disabled="store.busy"
                  @input="edited"
              /></label>
            </div>
            <template v-if="parameterCategory === 'presets'">
              <label class="field"
                ><FieldLabel name="预设名称与参考 m/z（JSON）" /><textarea
                  aria-label="预设名称与参考 m/z（JSON）"
                  v-model="presetText"
                  rows="5"
                  :disabled="store.busy"
                ></textarea>
              </label>
              <button v-if="auth.admin" class="save" :disabled="store.busy" @click="savePresets">
                保存全局预设
              </button>
            </template>
          </div>
        </section>
        <div class="parameter-state" :class="{ pending: unapplied }" aria-label="参数生效状态">
          <strong>{{
            unapplied
              ? '未应用草稿 · 与所选范围配置不同'
              : store.project?.unsaved
                ? '已应用未保存'
                : '已保存'
          }}</strong>
          <p>
            当前样本：{{ samples.find((s) => s.id === sample)?.parameters ? '样本例外' : '项目默认'
            }}{{ differsFromCurrent ? ' · 表单已修改，预览将使用表单参数' : '' }}
          </p>
        </div>
        <div class="actions parameter-apply-actions">
          <label class="application-scope"
            >应用范围<select
              aria-label="参数应用范围"
              v-model="applicationScope"
              :disabled="store.busy"
            >
              <option value="project">项目默认（保留样本例外）</option>
              <option value="sample">仅当前样本</option>
            </select></label
          >
          <button
            class="primary"
            :disabled="store.busy || (applicationScope === 'sample' && !sample)"
            @click="apply"
          >
            应用参数</button
          ><button class="restore" :disabled="!sample || store.busy" @click="clearParameters">
            清除样本例外</button
          ><button
            class="preview"
            :disabled="opened !== sample || !!job || store.busy"
            @click="startPreview"
          >
            预览细胞窗口
          </button>
        </div>
        <details>
          <summary>提取参数文件</summary>
          <div class="actions">
            <button
              class="download"
              :disabled="store.busy || !Object.keys(effectiveParameters).length"
              @click="exportParameters"
            >
              下载参数草稿
            </button>
            <label
              >加载参数草稿<input
                ref="configInput"
                type="file"
                accept=".json,application/json"
                :disabled="store.busy || !Object.keys(effectiveParameters).length"
                @change="loadConfig"
            /></label>
          </div>
        </details>
        <p v-if="jobNote" role="status">
          {{ jobNote }}；预览缓存写入服务器，不直接建立当前数据集。
        </p>
        <ProjectArtifacts scope="previews" :refresh-key="cellCount" />
      </div>
      <div class="card raw-signal-panel">
        <div class="raw-signal-header">
          <h2>原始信号</h2>
          <div class="tabs" role="group" aria-label="信号类型">
            <button
              v-for="(label, value) in {
                tic: 'TIC',
                eic: 'EIC',
                sum: '合并谱',
                single: '单扫描',
                cells: '细胞窗口',
              }"
              :key="value"
              :class="{ selected: kind === value }"
              :aria-pressed="kind === value"
              @click="kind = value"
            >
              {{ label }}
            </button>
          </div>
        </div>
        <div v-if="kind !== 'cells'" class="field-grid">
          <label
            ><FieldLabel name="MS level" /><input
              aria-label="MS level"
              v-model.number="ms"
              type="number"
              min="1"
              :disabled="store.busy" /></label
          ><label
            ><FieldLabel name="RT min（秒，空值全范围）" /><input
              aria-label="RT min（秒，空值全范围）"
              v-model="rtMin"
              type="number"
              :disabled="store.busy" /></label
          ><label
            ><FieldLabel name="RT max（秒）" /><input
              aria-label="RT max（秒）"
              v-model="rtMax"
              type="number"
              :disabled="store.busy" /></label
          ><template v-if="kind === 'eic'"
            ><label
              ><FieldLabel name="reference m/z" /><MassListInput
                aria-label="reference m/z"
                v-model="refs"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="ppm tolerance" /><input
                aria-label="ppm tolerance"
                v-model.number="ppm"
                type="number"
                step="any"
                :disabled="store.busy"
            /></label>
            <label
              >EIC 提取方式<select v-model="eicMethod" :disabled="store.busy">
                <option value="configured">沿用样本已应用参数</option>
                <option value="assigned_centroid">按质心分配</option>
                <option value="nearest_centroid">逐目标最近质心</option>
                <option value="profile_window">窗口 Profile 强度之和</option>
                <option value="profile_linear">Profile 线性插值</option>
              </select></label
            ></template
          ><template v-if="kind === 'sum'"
            ><label
              ><FieldLabel name="display mz_min" /><ScientificInput
                aria-label="display mz_min"
                v-model="mzMin"
                :decimals="4"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="display mz_max" /><ScientificInput
                aria-label="display mz_max"
                v-model="mzMax"
                :decimals="4"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="合谱方式" /><select
                aria-label="合谱方式"
                v-model="fast"
                :disabled="store.busy"
              >
                <option :value="true">快速固定网格</option>
                <option :value="false">高分辨率合谱</option>
              </select></label
            ><label
              ><FieldLabel name="bins" /><input
                aria-label="bins"
                v-model.number="bins"
                type="number"
                :disabled="store.busy" /></label
            ><label
              ><FieldLabel name="normalize" /><select
                aria-label="normalize"
                v-model="normalize"
                :disabled="store.busy"
              >
                <option :value="false">求和</option>
                <option :value="true">平均</option>
              </select></label
            ></template
          ><label v-if="kind === 'single'"
            ><FieldLabel name="scan_index（从 0 开始）" /><input
              aria-label="scan_index（从 0 开始）"
              v-model.number="scan"
              type="number"
              min="0"
              :max="Number(summary?.scan_count ?? 1) - 1"
              :disabled="store.busy"
          /></label>
        </div>
        <div class="actions raw-signal-actions">
          <button
            v-if="kind !== 'cells'"
            :class="{ primary: opened === sample && !currentPlot }"
            :disabled="opened !== sample || store.busy"
            @click="plot()"
          >
            更新图形</button
          ><button
            v-if="kind === 'single'"
            :disabled="scanPosition <= 0 || store.busy"
            @click="seekScan('step', -1)"
          >
            上一帧</button
          ><button
            v-if="kind === 'single'"
            :disabled="scanPosition >= scanCatalog.indices.length - 1 || store.busy"
            @click="seekScan('step', 1)"
          >
            下一帧</button
          ><button
            v-if="currentPlot"
            class="save"
            :disabled="store.busy"
            @click="store.download('raw', `${kind}.csv`, kind)"
          >
            下载完整数据 CSV
          </button>
          <button
            v-if="kind === 'cells' && signalOnly"
            class="preview"
            :disabled="opened !== sample || !!job || store.busy"
            @click="startPreview"
          >
            预览细胞窗口
          </button>
          <label class="raw-drag-control" v-if="['tic', 'eic', 'cells'].includes(kind)"
            ><FieldLabel name="拖动方式" /><select
              aria-label="拖动方式"
              v-model="selectRange"
              :disabled="store.busy"
            >
              <option :value="false">缩放</option>
              <option :value="true">选择合谱范围</option>
            </select></label
          >
        </div>
        <div v-if="kind === 'single' && scanCatalog.indices.length" class="field-grid">
          <label
            ><FieldLabel name="scan time（秒）" /><input
              aria-label="scan time（秒）"
              :value="scanTime"
              type="number"
              step="any"
              :disabled="store.busy"
              @change="
                seekScan('time', Number(($event.target as HTMLInputElement).value))
              " /></label
          ><label
            ><FieldLabel name="时间滑块" /><input
              aria-label="时间滑块"
              :value="scanTime"
              type="range"
              :min="scanCatalog.times[0]"
              :max="scanCatalog.times.at(-1)"
              step="any"
              :disabled="store.busy"
              @change="seekScan('time', Number(($event.target as HTMLInputElement).value))"
          /></label>
        </div>
        <p v-if="cellCount !== undefined && kind === 'cells'">
          检出 {{ cellCount }} 个细胞；预览不会直接建立当前数据。
          <RouterLink to="/extraction">前往提取批次 →</RouterLink>
        </p>
        <div
          v-if="currentPlot?.detail && Object.keys(currentPlot.detail).length"
          class="raw-detail-strip"
        >
          <span v-for="(value, key) in currentPlot.detail" :key="key" class="raw-detail-chip">
            <small>{{ detailLabels[String(key)] ?? key }}</small>
            <strong>{{ value }}</strong>
          </span>
        </div>
        <details v-if="comparisons.length && kind === 'cells'">
          <summary>本样本最近预览对比（最新在前，仅供调参）</summary>
          <table>
            <thead>
              <tr>
                <th>细胞 / 特征 SNR</th>
                <th>细胞数</th>
                <th>窗口中位扫描数</th>
                <th>特征数</th>
                <th>零值比例</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(item, i) in comparisons" :key="i">
                <td :title="JSON.stringify(item.parameters)">
                  {{ item.parameters.cell_snr }} / {{ item.parameters.feature_snr_threshold }}
                </td>
                <td>{{ item.cell_count }}</td>
                <td>{{ item.metrics?.median_scans ?? '—' }}</td>
                <td>{{ item.metrics?.features ?? '—' }}</td>
                <td>
                  {{
                    item.metrics?.zero_fraction == null
                      ? '—'
                      : (100 * item.metrics.zero_fraction).toFixed(2) + '%'
                  }}
                </td>
              </tr>
            </tbody>
          </table>
        </details>
        <CellWindowPlot
          v-if="currentPlot"
          :key="kind"
          :figure="currentPlot.figure"
          :name="`raw-${kind}`"
          :select-range="selectRange && ['tic', 'eic', 'cells'].includes(kind)"
          @range="selectedRange"
        />
        <p v-else class="muted">打开样本并生成图形后显示。</p>
      </div>
    </div>
    <SignalDiagnostics :sample="sample" :opened="opened" />
    <LockMassQc v-if="opened === sample" :sample="sample" />
  </section>
  <div v-else class="card empty-state">
    <h1>请先打开项目</h1>
    <RouterLink to="/projects">前往项目首页 →</RouterLink>
  </div>
</template>
<style scoped>
.raw-sample-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 9px 12px;
}
.raw-sample-select {
  display: flex;
  flex-direction: row;
  flex: 0 1 450px;
  align-items: center;
  min-width: 0;
  gap: 10px;
}
.raw-sample-select > span {
  flex-shrink: 0;
}
.raw-file-details[open] {
  flex-basis: 100%;
  padding-top: 8px;
  border-top: 1px solid var(--border);
}
.raw-file-details {
  flex: 1;
  min-width: 180px;
}
.raw-file-details > summary {
  font-size: 12px;
  color: var(--muted);
}
.raw-parameter-panel > h2 {
  margin-bottom: 10px;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--border);
  color: #284b55;
  font-size: 17px;
}
.raw-parameter-panel > h3 {
  margin: 12px 0 8px;
  font-size: 13px;
}
.raw-parameter-panel > p {
  margin-bottom: 10px;
  font-size: 12px;
}
.raw-parameter-panel .parameter-categories {
  gap: 4px;
}
.raw-parameter-panel .parameter-categories button {
  min-height: 30px;
  padding: 4px 8px;
  border-radius: 2px;
  font-size: 12px;
}
.raw-parameter-panel .parameter-categories .selected {
  border-color: #9ccbd3;
  background: #e8f4f6;
  color: var(--teal);
}
.raw-signal-panel {
  min-width: 0;
}
.raw-workflow.signal-only {
  grid-template-columns: minmax(0, 1fr);
}
.raw-signal-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}
.raw-signal-header > h2,
.raw-signal-header > .tabs {
  margin: 0;
}
.raw-signal-actions {
  margin: 8px 0;
}
.raw-drag-control {
  flex-direction: row;
  align-items: center;
  gap: 8px;
  min-width: 0;
  margin-left: auto;
}
.raw-drag-control select {
  width: auto;
  max-width: 100%;
}
.raw-parameter-panel .parameter-apply-actions {
  position: sticky;
  bottom: 0;
  z-index: var(--z-sticky);
  background: var(--surface);
  padding: 8px 0;
  border-top: 1px solid var(--border);
}
.raw-detail-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  padding: 6px 10px;
  margin: 6px 0;
  border: 1px solid var(--border);
  border-radius: var(--control-radius);
  background: var(--panel-soft);
}
.raw-detail-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
}
.raw-detail-chip small {
  color: var(--muted);
}
</style>
