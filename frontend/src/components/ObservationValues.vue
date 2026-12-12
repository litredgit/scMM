<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { AnalysisInfo } from '../api/types'
import { useWorkspace } from '../stores/workspace'
const props = defineProps<{ info: AnalysisInfo }>()
const emit = defineEmits<{ append: [key: string, values: string[]] }>()
const store = useWorkspace()
const columns = computed(() =>
  Object.entries(props.info.observation_summary ?? {}).filter(([, item]) => item.deferred),
)
const column = ref(''),
  query = ref(''),
  total = ref<number>(),
  offset = ref(0)
let generation = 0
watch(
  [() => props.info, column, query, () => store.current?.revision],
  () => {
    generation++
    offset.value = 0
    total.value = undefined
  },
  { flush: 'sync' },
)
async function load() {
  const id = ++generation
  const params = new URLSearchParams({
    revision: String(store.current?.revision),
    column: column.value,
    query: query.value,
    offset: String(offset.value),
  })
  const value = await store.read<{ total: number; rows: string[] }>(
    '/analysis/values?' + params,
    undefined,
    () => generation === id,
  )
  if (value && id === generation) {
    emit('append', column.value, [
      ...new Set([...(props.info.observations[column.value] ?? []), ...value.rows]),
    ])
    total.value = value.total
    offset.value += value.rows.length
  }
}
</script>
<template>
  <details v-if="columns.length">
    <summary>加载连续变量的分组选项</summary>
    <label
      >字段<select v-model="column">
        <option value="">选择字段</option>
        <option v-for="[key, item] in columns" :key="key" :value="key">
          {{ key }} · {{ item.count }} 个值 · {{ item.min }} 至 {{ item.max }}
        </option>
      </select></label
    >
    <label>查找值<input v-model="query" /></label>
    <button class="preview" :disabled="!column || store.busy || total === offset" @click="load">
      追加最多 200 个选项
    </button>
    <span v-if="total !== undefined">本次匹配已加载 {{ offset }} / {{ total }}</span>
    <small>仅增加下拉选项，计算仍使用完整数据。</small>
  </details>
</template>
