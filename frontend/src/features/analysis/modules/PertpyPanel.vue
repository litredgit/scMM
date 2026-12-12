<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import CalculationPanel from '../components/CalculationPanel.vue'
import PlotView from '../../../components/PlotView.vue'
import { useStoredPlot } from '../composables/useStoredPlot'
const { store, info, figure, draw: runDraw } = useStoredPlot(() => 'pertpy')
const options = reactive({
  condition: '',
  control: '',
  task: 'space',
  mode: 'CentroidSpace',
  layer: '',
  replicate_key: '',
  subgroup_key: '',
  reference: '',
  seed: 42,
  group_names: [] as string[],
})
const choices = computed(() => (info.value?.observations[options.condition] ?? []).filter(Boolean))
watch(
  () => options.condition,
  () => {
    options.control = ''
    options.group_names = []
  },
)
watch(
  () => options.task,
  (value) => {
    options.mode = value === 'latent' ? 'PCA' : 'CentroidSpace'
    if (value !== 'composition') {
      options.subgroup_key = ''
      options.reference = ''
    }
    if (value !== 'composition' && value !== 'latent') {
      options.replicate_key = ''
    }
  },
)
watch(
  () => options.subgroup_key,
  () => {
    options.reference = ''
  },
)
watch(
  () => [info.value?.token[0], info.value?.token[1], info.value?.observations, info.value?.layers],
  () => {
    const obs = info.value?.observations ?? {}
    const layers = info.value?.layers ?? []
    if (options.condition && !(options.condition in obs)) options.condition = ''
    const validChoices = new Set((obs[options.condition] ?? []).filter(Boolean))
    options.group_names = options.group_names.filter((item) => validChoices.has(item))
    if (options.control && !options.group_names.includes(options.control)) options.control = ''
    if (options.layer && !layers.includes(options.layer)) options.layer = ''
    if (options.replicate_key && !(options.replicate_key in obs)) options.replicate_key = ''
    if (options.subgroup_key && !(options.subgroup_key in obs)) options.subgroup_key = ''
    const validSubgroups = new Set(obs[options.subgroup_key] ?? [])
    if (options.reference && !validSubgroups.has(options.reference)) options.reference = ''
  },
)
const draw = (saved = false) =>
  runDraw(
    {
      ...options,
      layer: options.layer || null,
      replicate_key:
        options.task === 'composition' || options.task === 'latent'
          ? options.replicate_key || null
          : null,
      subgroup_key: options.task === 'composition' ? options.subgroup_key || null : null,
      reference: options.task === 'composition' ? options.reference || null : null,
    },
    saved,
  )
</script>
<template>
  <div class="card analysis-module-split">
    <CalculationPanel :has-result="!!figure">
      <h2>Pertpy 扰动分析</h2>
      <fieldset class="field-grid" :disabled="store.busy">
        <label
          >分析方式<select v-model="options.task">
            <option value="space">条件扰动空间</option>
            <option value="distance">条件距离热图</option>
            <option value="latent">对照相对的细胞潜空间</option>
            <option value="composition">独立重复亚群组成与 scCODA</option>
          </select></label
        >
        <label
          >条件列<select v-model="options.condition">
            <option value="">选择条件列</option>
            <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
          </select></label
        >
        <label
          >对照条件<select v-model="options.control">
            <option value="">选择对照</option>
            <option v-for="key in options.group_names" :key="key">{{ key }}</option>
          </select></label
        >
        <label v-if="options.task !== 'composition'"
          >强度层<select v-model="options.layer">
            <option value="">当前矩阵</option>
            <option v-for="key in info?.layers ?? []" :key="key">{{ key }}</option>
          </select></label
        >
        <label v-if="options.task === 'space' || options.task === 'latent'"
          >表示方法<select v-model="options.mode">
            <option
              v-for="name in options.task === 'space'
                ? ['CentroidSpace', 'PseudobulkSpace', 'DistanceSpace']
                : ['PCA', 'LDA', 'UMAP']"
              :key="name"
            >
              {{ name }}
            </option>
          </select></label
        >
        <label v-if="options.task === 'composition' || options.task === 'latent'">
          {{ options.task === 'composition' ? '独立重复列' : '匹配对照列' }}
          <select v-model="options.replicate_key">
            <option value="">选择观察列</option>
            <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
          </select>
        </label>
        <template v-if="options.task === 'composition'">
          <label
            >亚群标签列<select v-model="options.subgroup_key">
              <option value="">选择亚群列</option>
              <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
            </select></label
          >
          <label
            >参考亚群<select v-model="options.reference">
              <option value="">由 scCODA 选择</option>
              <option v-for="name in info?.observations[options.subgroup_key] ?? []" :key="name">
                {{ name }}
              </option>
            </select></label
          >
        </template>
        <label>随机种子<input v-model.number="options.seed" type="number" min="0" /></label>
      </fieldset>
      <fieldset class="check-list" :disabled="store.busy">
        <legend>分析条件（2–12）</legend>
        <label v-for="name in choices" :key="name">
          <input
            v-model="options.group_names"
            type="checkbox"
            :value="name"
            :disabled="options.group_names.length >= 12 && !options.group_names.includes(name)"
          />{{ name }}
        </label>
      </fieldset>
      <div class="actions">
        <button
          class="primary"
          :disabled="
            store.busy ||
            options.group_names.length < 2 ||
            !options.group_names.includes(options.control) ||
            typeof options.seed !== 'number' ||
            !Number.isInteger(options.seed) ||
            options.seed < 0 ||
            options.seed > 2147483647 ||
            (options.task === 'composition' && (!options.replicate_key || !options.subgroup_key))
          "
          :title="
            options.group_names.length < 2
              ? '至少需要选择 2 个分析条件'
              : !options.group_names.includes(options.control)
                ? '请确保对照组已包含在所选分析条件中'
                : options.task === 'composition' &&
                    (!options.replicate_key || !options.subgroup_key)
                  ? '组成分析需同时指定重复列与亚群列'
                  : ''
          "
          @click="draw()"
        >
          计算并绘制扰动结果
        </button>
        <button
          class="preview"
          :disabled="store.busy || !info?.figures.includes('pertpy')"
          :title="!info?.figures.includes('pertpy') ? '当前尚无已保存的扰动图' : ''"
          @click="draw(true)"
        >
          读取已保存扰动图
        </button>
      </div>
    </CalculationPanel>
    <div class="analysis-visualization">
      <PlotView v-if="figure" :figure="figure" name="pertpy" />
    </div>
  </div>
</template>
