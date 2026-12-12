<script setup lang="ts">
export type BatchFeatureRow = {
  mz: number
  status: 'candidate' | 'retained' | 'unretained' | 'outside' | 'excluded'
  retained_samples: number
  detected_cells: number
  summed_intensity: number | null
  min_zero_fraction: number | null
  max_zero_fraction: number | null
}

defineProps<{
  busy: boolean
  prepareOnly: boolean
  labels: Record<string, string>
  removed: Set<number>
  retainedPeaksCount: number
  selectionNote: string
  ambiguous: BatchFeatureRow[]
  visible: BatchFeatureRow[]
  located?: number | null
}>()

const masses = defineModel<string>('masses', { required: true })
const search = defineModel<string>('search', { required: true })
const filter = defineModel<string>('filter', { required: true })
const order = defineModel<string>('order', { required: true })
const page = defineModel<number>('page', { required: true })
const name = defineModel<string>('name', { required: true })

const emit = defineEmits<{
  applyMasses: [exclude: boolean]
  exportRetainedPeaks: []
  choosePeak: [mz: number]
  locateMz: [mz: number]
  setExcluded: [targets: number[], exclude: boolean]
  saveList: []
  exportFeatures: []
}>()
</script>

<template>
  <section class="feature-table">
    <div v-if="prepareOnly">
      <textarea
        v-model="masses"
        aria-label="输入待纳入或排除的 m/z"
        placeholder="粘贴 m/z，以空格或换行分隔"
      />
      <div class="actions">
        <button :disabled="!masses.trim()" @click="emit('applyMasses', false)">纳入</button>
        <button :disabled="!masses.trim()" @click="emit('applyMasses', true)">排除</button>
        <span>已排除 {{ removed.size }} 项</span>
        <button
          class="download"
          :disabled="!retainedPeaksCount"
          @click="emit('exportRetainedPeaks')"
        >
          导出保留峰 CSV
        </button>
      </div>
      <p v-if="selectionNote" role="status">{{ selectionNote }}</p>
    </div>
    <div class="actions">
      <input v-model="search" aria-label="查找 m/z" placeholder="查找 m/z" />
      <select v-model="filter" aria-label="特征状态">
        <option value="">全部特征</option>
        <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option>
      </select>
      <select v-model="order" aria-label="叠加谱 m/z 排序">
        <option value="intensity">强度降序</option>
        <option value="mz">m/z 升序</option>
      </select>
    </div>
    <div v-if="ambiguous.length" class="actions">
      <span>选择重叠峰</span>
      <button v-for="hit in ambiguous" :key="hit.mz" @click="emit('choosePeak', hit.mz)">
        {{ hit.mz.toPrecision(10) }}
      </button>
    </div>
    <div class="feature-table-scroll">
      <table>
        <thead>
          <tr>
            <th>m/z</th>
            <th>强度</th>
            <th>状态</th>
            <th v-if="prepareOnly">纳入</th>
            <th v-else>检出细胞</th>
            <th v-if="!prepareOnly">零值比例</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in visible.slice(page * 25, (page + 1) * 25)"
            :key="row.mz"
            :class="{ 'located-peak': located === row.mz }"
          >
            <td>
              <button
                v-if="row.summed_intensity !== null && row.status !== 'outside'"
                class="text-button"
                :title="String(row.mz)"
                @click="emit('locateMz', row.mz)"
              >
                {{ row.mz.toPrecision(10) }}
              </button>
              <span v-else :title="String(row.mz)">{{ row.mz.toPrecision(10) }}</span>
            </td>
            <td>{{ row.summed_intensity?.toExponential(2) ?? '—' }}</td>
            <td>{{ removed.has(row.mz) ? labels.excluded : labels[row.status] }}</td>
            <td v-if="prepareOnly">
              <input
                type="checkbox"
                :aria-label="`纳入 ${row.mz}`"
                :disabled="row.status === 'outside'"
                :checked="row.status !== 'outside' && !removed.has(row.mz)"
                @change="
                  emit('setExcluded', [row.mz], !($event.target as HTMLInputElement).checked)
                "
              />
            </td>
            <td v-else>{{ row.detected_cells }}</td>
            <td v-if="!prepareOnly">
              {{
                row.min_zero_fraction === null
                  ? '—'
                  : (row.min_zero_fraction * 100).toFixed(1) + '%'
              }}<template
                v-if="
                  row.max_zero_fraction !== null && row.max_zero_fraction !== row.min_zero_fraction
                "
                >–{{ (row.max_zero_fraction * 100).toFixed(1) }}%</template
              >
            </td>
          </tr>
          <tr v-if="!visible.length">
            <td :colspan="prepareOnly ? 4 : 5" class="muted">没有符合筛选条件的特征。</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="actions">
      <button :disabled="page === 0" @click="page--">上一页</button>
      <span
        >{{ visible.length ? page * 25 + 1 : 0 }}–{{ Math.min((page + 1) * 25, visible.length) }} /
        {{ visible.length }}</span
      >
      <button :disabled="(page + 1) * 25 >= visible.length" @click="page++">下一页</button>
    </div>
    <div v-if="!prepareOnly" class="actions">
      <input
        v-model="name"
        maxlength="100"
        style="flex: 1 1 160px"
        placeholder="新清单名称"
        aria-label="保存的 m/z 清单名称"
      />
      <button class="save" :disabled="busy || !name.trim()" @click="emit('saveList')">
        保存为清单
      </button>
      <button class="download" @click="emit('exportFeatures')">特征 CSV 导出</button>
    </div>
  </section>
</template>

<style scoped>
.feature-table {
  display: grid;
  gap: 8px;
}
.feature-table-scroll {
  max-height: 410px;
  overflow: auto;
}
.feature-table-scroll thead {
  position: sticky;
  top: 0;
  z-index: var(--z-sticky);
  background: var(--surface);
}
.feature-table input:not([type='checkbox']) {
  width: 125px;
}
.feature-table select {
  width: 150px;
}
.feature-table textarea {
  width: 100%;
  min-width: 0;
  min-height: 70px;
}
.located-peak {
  background: #eef4fb;
}
.feature-table td button {
  padding: 2px 5px;
  font-variant-numeric: tabular-nums;
}
</style>
