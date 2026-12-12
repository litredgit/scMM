<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { workspaceBlob, saveBlob } from '../../api/workspaceDownload'
import { useWorkspace } from '../../stores/workspace'

const props = defineProps<{ source: string; version: string; feature: string }>()
const store = useWorkspace()
const targets = ref<
  { feature_id: string; charge?: number; start: number | null; stop: number | null }[]
>([])
const error = ref('')
watch(
  () => [store.project?.path, props.source, props.version],
  () => {
    targets.value = []
    error.value = ''
  },
)
const form = reactive({
  model: 'exploris_480',
  polarity: '',
  resolution: undefined as number | undefined,
  agc: null as number | null,
  max_it: undefined as number | undefined,
  isolation: undefined as number | undefined,
  isolation_offset: 0,
  hcd_mode: 'Normalized',
  microscans: 1,
  spectrum_type: 'Profile',
  runtime: undefined as number | undefined,
  scheduled: false,
  first_mass: null as number | null,
  last_mass: null as number | null,
})
const collision = ref('')
const working = ref(false)
const hcdValues = computed(() => {
  const parts = collision.value.split(/[,，]/).map((text) => text.trim())
  if (!parts.length || parts.some((part) => !part)) return []
  return parts.map(Number)
})
const isExploris = computed(() => form.model.startsWith('exploris_'))
const ready = computed(
  () =>
    !!props.version &&
    !!form.polarity &&
    typeof form.resolution === 'number' &&
    Number.isInteger(form.resolution) &&
    form.resolution > 0 &&
    typeof form.max_it === 'number' &&
    Number.isInteger(form.max_it) &&
    form.max_it > 0 &&
    typeof form.isolation === 'number' &&
    Number.isFinite(form.isolation) &&
    form.isolation > 0 &&
    typeof form.runtime === 'number' &&
    Number.isFinite(form.runtime) &&
    form.runtime > 0 &&
    (isExploris.value
      ? form.agc === null ||
        (form.agc as unknown) === '' ||
        (typeof form.agc === 'number' && Number.isFinite(form.agc) && form.agc > 0)
      : typeof form.agc === 'number' && Number.isFinite(form.agc) && form.agc > 0) &&
    hcdValues.value.length >= 1 &&
    hcdValues.value.length <= 5 &&
    hcdValues.value.every((value) => Number.isFinite(value) && value > 0) &&
    targets.value.length > 0 &&
    targets.value.every(
      (row) =>
        typeof row.charge === 'number' &&
        Number.isInteger(row.charge) &&
        row.charge >= 0 &&
        row.charge <= 100 &&
        (!form.scheduled ||
          (typeof row.start === 'number' &&
            Number.isFinite(row.start) &&
            row.start >= 0 &&
            typeof row.stop === 'number' &&
            Number.isFinite(row.stop) &&
            row.stop > row.start)),
    ),
)
function add() {
  if (props.feature && !targets.value.some((row) => row.feature_id === props.feature))
    targets.value.push({ feature_id: props.feature, start: null, stop: null })
}
async function download() {
  const workspace = store.current
  const source = props.source
  const version = props.version
  if (!workspace) return
  working.value = true
  error.value = ''
  try {
    const payload = await workspaceBlob('/lipids/prm', {
      workspace: workspace.workspace_id,
      method: 'POST',
      isCurrent: () =>
        store.current?.workspace_id === workspace.workspace_id &&
        store.current?.revision === workspace.revision &&
        props.source === source &&
        props.version === version,
      body: {
        revision: workspace.revision,
        source,
        version,
        targets: targets.value.map((row) => ({
          ...row,
          start: form.scheduled && typeof row.start === 'number' ? row.start : null,
          stop: form.scheduled && typeof row.stop === 'number' ? row.stop : null,
        })),
        settings: {
          ...form,
          agc: typeof form.agc === 'number' && Number.isFinite(form.agc) ? form.agc : null,
          first_mass:
            typeof form.first_mass === 'number' && Number.isFinite(form.first_mass)
              ? form.first_mass
              : null,
          last_mass:
            typeof form.last_mass === 'number' && Number.isFinite(form.last_mass)
              ? form.last_mass
              : null,
          hcd: hcdValues.value,
        },
      },
    })
    saveBlob(payload, 'scmm-prm.zip')
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '导出失败。'
  } finally {
    working.value = false
  }
}
</script>

<template>
  <details v-if="version" class="card">
    <summary>PRM／tMS² 靶标与采集参数</summary>
    <fieldset class="field-grid" :disabled="working || store.busy">
      <label
        >平台<select v-model="form.model">
          <option value="q_exactive">Q Exactive</option>
          <option value="q_exactive_hf">Q Exactive HF</option>
          <option value="q_exactive_hfx">Q Exactive HF-X</option>
          <option value="exploris_120">Orbitrap Exploris 120</option>
          <option value="exploris_240">Orbitrap Exploris 240</option>
          <option value="exploris_480">Orbitrap Exploris 480</option>
        </select></label
      >
      <label
        >极性<select v-model="form.polarity">
          <option value="">选择极性</option>
          <option value="Positive">正离子</option>
          <option value="Negative">负离子</option>
        </select></label
      >
      <label>分辨率<input v-model.number="form.resolution" type="number" min="1" /></label>
      <label>AGC 靶值<input v-model.number="form.agc" type="number" min="0" step="any" /></label>
      <label>最大注入时间（ms）<input v-model.number="form.max_it" type="number" min="1" /></label>
      <label
        >隔离窗口（m/z）<input v-model.number="form.isolation" type="number" min="0.4" step="any"
      /></label>
      <label
        >方法总时长（min）<input v-model.number="form.runtime" type="number" min="0.01" step="any"
      /></label>
      <label>碰撞能量（逗号分隔）<input v-model="collision" /></label>
      <label
        >碰撞能量单位<select v-model="form.hcd_mode">
          <option value="Normalized">NCE</option>
          <option value="Absolute">绝对能量</option>
        </select></label
      >
      <label class="inline-check"
        ><input v-model="form.scheduled" type="checkbox" />指定逐离子采集时段</label
      >
    </fieldset>
    <div class="actions">
      <button
        :disabled="
          store.busy || working || !feature || targets.some((row) => row.feature_id === feature)
        "
        :title="!feature ? '请先在谱图或列表选择一个特征' : ''"
        @click="add"
      >
        添加当前实测特征
      </button>
    </div>
    <table v-if="targets.length">
      <thead>
        <tr>
          <th>特征 ID</th>
          <th>电荷数</th>
          <th v-if="form.scheduled">开始（min）</th>
          <th v-if="form.scheduled">结束（min）</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, index) in targets" :key="row.feature_id">
          <td>{{ row.feature_id }}</td>
          <td>
            <input
              v-model.number="row.charge"
              :aria-label="`电荷数 ${row.feature_id}`"
              type="number"
              min="0"
              max="100"
            />
          </td>
          <td v-if="form.scheduled">
            <input
              v-model.number="row.start"
              :aria-label="`开始 ${row.feature_id}`"
              type="number"
              min="0"
              step="any"
            />
          </td>
          <td v-if="form.scheduled">
            <input
              v-model.number="row.stop"
              :aria-label="`结束 ${row.feature_id}`"
              type="number"
              min="0"
              step="any"
            />
          </td>
          <td>
            <button :disabled="working || store.busy" @click="targets.splice(index, 1)">
              移除
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <button
      class="download"
      :disabled="!ready || working || store.busy"
      :title="
        !targets.length
          ? '请至少添加一个目标特征'
          : !ready
            ? '请检查碰撞能量、电荷数及计划 RT 起止范围'
            : store.busy || working
              ? '正在生成导出包'
              : ''
      "
      @click="download"
    >
      下载靶标与参数 ZIP
    </button>
    <p v-if="error" role="alert">{{ error }}</p>
  </details>
</template>
