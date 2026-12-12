<script setup lang="ts">
import { ref, watch } from 'vue'
import { useReadScope } from '../../api/readScope'
import DataTable from '../../components/DataTable.vue'
import { useWorkspace } from '../../stores/workspace'
import type { TimeResult, TimeResultView } from '../analysis/composables/useTimeAnalysis'

const store = useWorkspace()
const results = ref<TimeResult[]>([])
const key = ref('')
const result = ref<TimeResultView>()
const tableNames: Record<string, string> = {
  cells: '细胞轨迹表',
  windows: '窗口表',
  features: '特征表',
  clusters: '趋势簇表',
  summary: '摘要表',
}
const identity = () => [store.current?.workspace_id, store.project?.path, store.current?.revision]
const listScope = useReadScope(identity, () => void refresh())
const resultScope = useReadScope(() => [identity(), key.value])

async function refresh() {
  result.value = undefined
  results.value = []
  const accept = listScope.begin()
  const catalog = await store.read<{ results: TimeResult[] }>(
    '/analysis/time?limit=1',
    undefined,
    accept,
  )
  if (!accept() || !catalog) return
  results.value = catalog.results.filter((entry) => entry.valid)
  if (!results.value.some((entry) => entry.key === key.value))
    key.value = results.value[0]?.key ?? ''
}
watch(identity, () => void refresh(), { immediate: true })
watch(key, () => {
  result.value = undefined
})

async function load() {
  const accept = resultScope.begin()
  const value = await store.read<TimeResultView>(
    '/analysis/time/result?key=' + encodeURIComponent(key.value),
    undefined,
    accept,
  )
  if (accept() && value) result.value = value
}
</script>

<template>
  <details v-if="results.length" class="card">
    <summary>命名时间结果</summary>
    <div class="actions">
      <label class="inline-field">
        选择命名时间结果
        <select v-model="key" aria-label="选择命名时间结果" :disabled="store.busy">
          <option v-for="entry in results" :key="entry.key" :value="entry.key">
            {{ entry.key }}
          </option>
        </select>
      </label>
      <button class="preview" :disabled="store.busy || !key" @click="load">读取时间结果表</button>
      <button
        class="download"
        :disabled="store.busy || !key"
        @click="store.download('time_result', 'scmm-time-result.zip', key)"
      >
        下载完整时间结果 ZIP
      </button>
    </div>
    <template v-if="result">
      <details>
        <summary>查看生效参数</summary>
        <pre>{{ JSON.stringify(result.parameters, null, 2) }}</pre>
      </details>
      <details v-for="(table, name) in result.tables" :key="name">
        <summary>{{ tableNames[name] ?? name }} · 共 {{ table.total }} 行</summary>
        <DataTable :table="table" />
      </details>
    </template>
  </details>
</template>
