<script setup lang="ts">
import { reactive, watch } from 'vue'
import CalculationPanel from '../components/CalculationPanel.vue'
import PlotView from '../../../components/PlotView.vue'
import { useStoredPlot } from '../composables/useStoredPlot'

const { store, info, figure, draw: runDraw } = useStoredPlot(() => 'wgcna')
const options = reactive({
  layer: '',
  sample_key: '',
  top_features: 300,
  method: 'pearson',
  network: 'signed',
  power: 0,
  min_module_size: 10,
  deep_split: 2,
  merge_height: 0.25,
  view: 'power',
  traits: [] as string[],
})
watch(
  () => [info.value?.token[0], info.value?.token[1], info.value?.observations, info.value?.layers],
  () => {
    const obs = info.value?.observations ?? {}
    const layers = info.value?.layers ?? []
    if (options.layer && !layers.includes(options.layer)) options.layer = ''
    if (options.sample_key && !(options.sample_key in obs)) options.sample_key = ''
    options.traits = options.traits.filter((key) => key in obs)
  },
)
const draw = (saved = false) =>
  runDraw(
    {
      ...options,
      layer: options.layer || null,
      traits: options.view === 'traits' ? options.traits : [],
    },
    saved,
  )
</script>

<template>
  <div class="card analysis-module-split">
    <CalculationPanel :has-result="!!figure">
      <h2>WGCNA</h2>
      <fieldset class="field-grid" :disabled="store.busy">
        <label
          >强度层<select v-model="options.layer">
            <option value="">当前矩阵</option>
            <option v-for="key in info?.layers ?? []" :key="key">{{ key }}</option>
          </select></label
        >
        <label
          >独立重复列<select v-model="options.sample_key">
            <option value="">按细胞描述</option>
            <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
          </select></label
        >
        <label
          >最大特征数<input v-model.number="options.top_features" type="number" min="3" max="500"
        /></label>
        <label
          >相关系数<select v-model="options.method">
            <option value="pearson">Pearson</option>
            <option value="spearman">Spearman</option>
          </select></label
        >
        <label
          >网络类型<select v-model="options.network">
            <option value="signed">有符号</option>
            <option value="signed hybrid">有符号混合</option>
            <option value="unsigned">绝对相关</option>
          </select></label
        >
        <label
          >软阈值 β（0 为自动）<input v-model.number="options.power" type="number" min="0" max="40"
        /></label>
        <label
          >最小模块特征数<input
            v-model.number="options.min_module_size"
            type="number"
            min="2"
            max="500"
        /></label>
        <label
          >查看图形<select v-model="options.view">
            <option value="power">软阈值诊断</option>
            <option value="tree">模块树</option>
            <option value="tom">TOM 热图</option>
            <option value="eigengenes">模块得分热图</option>
            <option value="traits">模块与性状相关图</option>
            <option value="network">网络图</option>
          </select></label
        >
        <label v-if="options.view === 'traits'"
          >性状列（最多 5 项）<select v-model="options.traits" multiple>
            <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
          </select></label
        >
      </fieldset>
      <details>
        <summary>模块切分参数</summary>
        <fieldset class="field-grid" :disabled="store.busy">
          <label
            >切分灵敏度<input v-model.number="options.deep_split" type="number" min="0" max="4"
          /></label>
          <label
            >模块合并高度<input
              v-model.number="options.merge_height"
              type="number"
              min="0"
              max="2"
              step="0.05"
          /></label>
        </fieldset>
      </details>
      <p class="muted">
        选择独立重复列后，每个重复的细胞强度先求均值。按细胞处理时，性状相关仅供描述。
      </p>
      <div class="actions">
        <button
          class="primary"
          :disabled="
            store.busy ||
            typeof options.top_features !== 'number' ||
            !Number.isInteger(options.top_features) ||
            options.top_features < 3 ||
            options.top_features > 500 ||
            typeof options.power !== 'number' ||
            !Number.isInteger(options.power) ||
            options.power < 0 ||
            options.power > 40 ||
            typeof options.min_module_size !== 'number' ||
            !Number.isInteger(options.min_module_size) ||
            options.min_module_size < 2 ||
            options.min_module_size > 500 ||
            typeof options.deep_split !== 'number' ||
            !Number.isInteger(options.deep_split) ||
            options.deep_split < 0 ||
            options.deep_split > 4 ||
            typeof options.merge_height !== 'number' ||
            !Number.isFinite(options.merge_height) ||
            options.merge_height < 0 ||
            options.merge_height > 2 ||
            (options.view === 'traits' && (!options.traits.length || options.traits.length > 5))
          "
          :title="
            options.view === 'traits' && (!options.traits.length || options.traits.length > 5)
              ? '性状相关视图需选择 1–5 个性状列'
              : '请检查数值参数范围'
          "
          @click="draw()"
        >
          计算 WGCNA 并绘图
        </button>
        <button
          class="preview"
          :disabled="store.busy || !info?.figures.includes('wgcna')"
          :title="!info?.figures.includes('wgcna') ? '当前尚无已保存的 WGCNA 图' : ''"
          @click="draw(true)"
        >
          读取已保存 WGCNA 图
        </button>
      </div>
    </CalculationPanel>
    <div class="analysis-visualization">
      <PlotView v-if="figure" :figure="figure" name="wgcna" />
    </div>
  </div>
</template>
