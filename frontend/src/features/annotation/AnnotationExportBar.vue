<script setup lang="ts">
defineProps<{
  busy: boolean
  validVersion: boolean
  quantitationAvailable: boolean
}>()

const emit = defineEmits<{
  download: [kind: 'matrix' | 'candidates' | 'isotopes' | 'rules']
}>()
</script>

<template>
  <section id="lipid-export" class="task-section">
    <h3>下载注释与核对结果</h3>
    <details class="inline-explanation">
      <summary>查看说明</summary>
      <p>CSV 使用当前筛选条件，包含全部细胞；不会只导出当前页或选中特征。</p>
    </details>
    <div class="lipid-downloads">
      <button
        class="save"
        :disabled="busy || !validVersion || !quantitationAvailable"
        @click="emit('download', 'matrix')"
      >
        导出筛选矩阵 CSV</button
      ><button
        class="save"
        :disabled="busy || !validVersion"
        @click="emit('download', 'candidates')"
      >
        导出候选明细 CSV</button
      ><button class="save" :disabled="busy || !validVersion" @click="emit('download', 'isotopes')">
        导出完整同位素关系 CSV</button
      ><button class="save" :disabled="busy || !validVersion" @click="emit('download', 'rules')">
        导出版本规则 JSON
      </button>
    </div>
  </section>
</template>
