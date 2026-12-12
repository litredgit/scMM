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
    <div class="lipid-downloads">
      <button
        class="download"
        :disabled="busy || !validVersion || !quantitationAvailable"
        @click="emit('download', 'matrix')"
      >
        导出筛选矩阵 CSV</button
      ><button
        class="download"
        :disabled="busy || !validVersion"
        @click="emit('download', 'candidates')"
      >
        导出候选明细 CSV</button
      ><button
        class="download"
        :disabled="busy || !validVersion"
        @click="emit('download', 'isotopes')"
      >
        导出完整同位素关系 CSV</button
      ><button
        class="download"
        :disabled="busy || !validVersion"
        @click="emit('download', 'rules')"
      >
        导出版本规则 JSON
      </button>
    </div>
  </section>
</template>
