<script setup lang="ts">
import { ref, watch } from 'vue'
import type { LipidInfo } from './lipids'
import { useWorkspace } from '../../stores/workspace'
const props = defineProps<{ source: string; version: string; versions: LipidInfo['versions'] }>()
const store = useWorkspace()
const before = ref('')
const offset = ref(0)
const result = ref<{
  total: number
  rows: { feature: string; added: number; removed: number; ranked: boolean; review: boolean }[]
}>()
let generation = 0
watch(
  () => [
    store.current?.revision,
    store.current?.workspace_id,
    props.source,
    props.version,
    before.value,
  ],
  () => {
    generation++
    result.value = undefined
    offset.value = 0
  },
  { flush: 'sync' },
)
async function compare(start: number) {
  const id = ++generation
  const query = new URLSearchParams({
    revision: String(store.current?.revision),
    before: before.value,
    after: props.version,
    source: props.source,
    offset: String(start),
  })
  const value = await store.read<NonNullable<typeof result.value>>(
    '/lipids/compare?' + query,
    undefined,
    () => id === generation,
  )
  if (value && id === generation) {
    result.value = value
    offset.value = start
  }
}
</script>
<template>
  <details>
    <summary>比较注释版本</summary>
    <label
      >基准版本<select v-model="before">
        <option value="">请选择</option>
        <option
          v-for="v in versions.filter((v) => v.valid && v.id !== version)"
          :key="v.id"
          :value="v.id"
        >
          {{ v.label }} · {{ v.id.slice(0, 8) }}
        </option>
      </select></label
    >
    <button
      class="preview"
      :disabled="store.busy || !before || before === version"
      @click="compare(0)"
    >
      与查看版本比较
    </button>
    <div v-if="result" class="table-scroll" style="max-height: 220px">
      <p>变化特征 {{ result.total }} · 排序比较仅含共有候选，人工决定包括选择、命名及审核标记。</p>
      <button :disabled="!offset" @click="compare(offset - 50)">上一页</button
      ><button :disabled="offset + 50 >= result.total" @click="compare(offset + 50)">下一页</button>
      <table>
        <thead>
          <tr>
            <th>特征</th>
            <th>新增</th>
            <th>移除</th>
            <th>排序变化</th>
            <th>人工决定变化</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in result.rows" :key="row.feature">
            <td>{{ row.feature }}</td>
            <td>{{ row.added }}</td>
            <td>{{ row.removed }}</td>
            <td>{{ row.ranked ? '是' : '否' }}</td>
            <td>{{ row.review ? '是' : '否' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </details>
</template>
