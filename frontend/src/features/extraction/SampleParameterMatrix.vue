<script setup lang="ts">
import ProcessingFields from '../raw/ProcessingFields.vue'
import { displayName } from '../../help/labels'

defineProps<{
  busy: boolean
  active: boolean
  parameterIds: string[]
  parameterKeys: string[]
  parameterSections: { title: string; fields: string[] }[]
  parameterDrafts: Record<string, Record<string, unknown>>
  samples: { id: string; parameters?: unknown }[]
  sampleNames: Record<string, string>
  comparisonFields: string[]
  parameterRows: [string, Record<string, unknown>][]
  displayParameter: (value: unknown) => string
}>()

const compareParameters = defineModel<boolean>('compareParameters', { required: true })
const parameterSample = defineModel<string>('parameterSample', { required: true })
const copyField = defineModel<string>('copyField', { required: true })
const comparisonSection = defineModel<string>('comparisonSection', { required: true })
const comparisonPage = defineModel<number>('comparisonPage', { required: true })

const emit = defineEmits<{
  saveParameters: [sampleId?: string]
  copyParameters: [sampleId: string, field?: string]
  editSampleParameters: [sampleId: string]
}>()
</script>

<template>
  <div>
    <h3>逐样本细胞提取参数</h3>
    <div class="actions parameter-display">
      <button :aria-pressed="!compareParameters" @click="compareParameters = false">
        逐样本编辑
      </button>
      <button :aria-pressed="compareParameters" @click="compareParameters = true">按组对照</button>
      <span>{{ parameterIds.length }} 个样本</span>
    </div>
    <div v-if="!compareParameters && parameterSample" class="sample-parameter-editor">
      <aside class="sample-parameter-list" aria-label="参数样本">
        <button
          v-for="id in parameterIds"
          :key="id"
          :aria-pressed="id === parameterSample"
          @click="parameterSample = id"
        >
          {{ sampleNames[id] || id }}
          <small>{{
            samples.find((row) => row.id === id)?.parameters ? '样本例外' : '项目默认'
          }}</small>
        </button>
      </aside>
      <div class="sample-parameter-fields" data-scmm-view-state>
        <ProcessingFields
          :key="parameterSample"
          v-model="parameterDrafts[parameterSample]!"
          :fields="parameterKeys"
          :sections="parameterSections"
          :aria-prefix="parameterSample"
          :disabled="active || busy"
        />
        <div class="actions parameter-editor-actions">
          <button :disabled="active || busy" @click="emit('saveParameters', parameterSample)">
            应用当前样本参数
          </button>
          <button
            :disabled="active || busy || parameterIds.length < 2"
            :title="parameterIds.length < 2 ? '至少需要 2 个样本' : ''"
            @click="emit('copyParameters', parameterSample)"
          >
            复制整套到全部草稿
          </button>
          <label
            >复制单项<select v-model="copyField" aria-label="要复制的参数">
              <option value="">选择参数</option>
              <optgroup
                v-for="section in parameterSections"
                :key="section.title"
                :label="section.title"
              >
                <option v-for="field in section.fields" :key="field" :value="field">
                  {{ displayName(field) }}
                </option>
              </optgroup>
            </select></label
          >
          <button
            :disabled="active || busy || !copyField || parameterIds.length < 2"
            :title="
              parameterIds.length < 2
                ? '至少需要 2 个样本'
                : !copyField
                  ? '请先选择要复制的参数'
                  : ''
            "
            @click="emit('copyParameters', parameterSample, copyField)"
          >
            复制该项到全部草稿
          </button>
          <button class="primary" :disabled="active || busy" @click="emit('saveParameters')">
            应用全部样本参数
          </button>
        </div>
      </div>
    </div>
    <template v-else-if="compareParameters">
      <label data-scmm-view-state style="max-width: 240px"
        >对照参数组<select v-model="comparisonSection" @change="comparisonPage = 0">
          <option v-for="section in parameterSections" :key="section.title">
            {{ section.title }}
          </option>
        </select></label
      >
      <div class="table-scroll parameter-comparison">
        <table>
          <thead>
            <tr>
              <th>样本</th>
              <th v-for="key in comparisonFields" :key="key"><FieldLabel :name="key" /></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="[id, values] in parameterRows" :key="id">
              <td>
                <button class="text-button" @click="emit('editSampleParameters', id)">
                  {{ sampleNames[id] || id }}
                </button>
              </td>
              <td v-for="key in comparisonFields" :key="key">
                {{ displayParameter(values[key]) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="parameterIds.length > 25" class="actions">
        <button :disabled="!comparisonPage" @click="comparisonPage--">上一页参数</button>
        <span>{{ comparisonPage + 1 }} / {{ Math.ceil(parameterIds.length / 25) }}</span>
        <button
          :disabled="(comparisonPage + 1) * 25 >= parameterIds.length"
          @click="comparisonPage++"
        >
          下一页参数
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.sample-parameter-editor {
  display: grid;
  grid-template-columns: minmax(140px, 200px) minmax(0, 1fr);
  align-items: start;
  gap: 10px;
}
.sample-parameter-list {
  max-height: 410px;
  overflow: auto;
  display: grid;
  gap: 4px;
}
.sample-parameter-list button {
  justify-content: flex-start;
  text-align: left;
  overflow-wrap: anywhere;
}
.sample-parameter-list small {
  display: block;
}
.sample-parameter-fields {
  min-width: 0;
}
.sample-parameter-fields :deep(.parameter-sections) {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-items: start;
  gap: 6px;
}
.sample-parameter-fields :deep(.parameter-section) {
  margin: 0;
  padding: 7px 9px;
  border: 1px solid var(--border);
  border-radius: var(--control-radius);
  background: var(--panel-soft);
}
.parameter-editor-actions {
  flex-wrap: wrap;
  align-items: end;
}
.parameter-comparison {
  max-height: 430px;
  overflow: auto;
}
.parameter-comparison th {
  position: sticky;
  top: 0;
  z-index: 1;
  white-space: normal;
}
</style>
