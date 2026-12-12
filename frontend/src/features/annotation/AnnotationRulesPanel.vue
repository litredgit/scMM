<script setup lang="ts">
import DataTableView from '../../components/DataTable.vue'
import type { DataTable } from '../../api/types'
import type { LipidInfo, LipidRules } from './lipids'

defineProps<{
  busy: boolean
  isAdmin: boolean
  info?: LipidInfo
  rules: LipidRules
  imported: boolean
  preset: string
  presetName: string
  ruleOffset: number
  limit: number
  rulesTable: DataTable
  validVersion: boolean
}>()

const emit = defineEmits<{
  'update:preset': [value: string]
  'update:presetName': [value: string]
  'update:ruleOffset': [value: number]
  importFile: [event: Event]
  choosePreset: []
  template: []
  savePreset: []
  applyRules: []
}>()

function onPresetChange(event: Event) {
  emit('update:preset', (event.target as HTMLSelectElement).value)
  emit('choosePreset')
}
</script>

<template>
  <fieldset :disabled="busy">
    <legend>评分规则与预设</legend>
    <details class="inline-explanation">
      <summary>查看说明</summary>
      <p>
        先按绝对 ppm 的 0–2、&gt;2–5、&gt;5
        三档排序，档内按类别分＋加合物分排序，同分并列。没有内置评分规则。
      </p>
    </details>
    <div class="field-grid">
      <label
        ><FieldLabel
          name="导入规则"
          text="支持 JSON 和 CSV；只读取声明式分值，不执行代码。格式见参数文档。" /><input
          aria-label="导入脂质规则"
          type="file"
          accept=".json,.csv"
          @change="emit('importFile', $event)"
      /></label>
      <label
        ><FieldLabel name="规则预设" /><select
          aria-label="脂质规则预设"
          :value="preset"
          @change="onPresetChange"
        >
          <option value="">选择已保存预设</option>
          <option v-for="(_, name) in info?.presets" :key="name" :value="name">
            {{ name }}
          </option>
        </select></label
      >
      <label
        ><FieldLabel name="预设名称" /><input
          aria-label="脂质预设名称"
          :value="presetName"
          maxlength="200"
          @input="emit('update:presetName', ($event.target as HTMLInputElement).value)"
      /></label>
    </div>
    <div class="actions">
      <button class="download" @click="emit('template')">下载空规则模板</button
      ><button
        v-if="isAdmin"
        class="save"
        :disabled="!presetName.trim()"
        :title="!presetName.trim() ? '请先输入预设名称' : ''"
        @click="emit('savePreset')"
      >
        保存为规则预设</button
      ><button class="primary" :disabled="!validVersion || !imported" @click="emit('applyRules')">
        应用规则排序
      </button>
    </div>
    <details class="lipid-rule-preview">
      <summary>查看规则（{{ rules.rules.length }} 项）{{ imported ? ' · 尚未应用' : '' }}</summary>
      <DataTableView :table="rulesTable" />
      <div v-if="rules.rules.length > limit" class="actions">
        <button
          :disabled="ruleOffset === 0"
          @click="emit('update:ruleOffset', Math.max(0, ruleOffset - limit))"
        >
          规则上一页
        </button>
        <span
          >第 {{ Math.floor(ruleOffset / limit) + 1 }} /
          {{ Math.ceil(rules.rules.length / limit) }} 页</span
        >
        <button
          :disabled="ruleOffset + limit >= rules.rules.length"
          @click="emit('update:ruleOffset', ruleOffset + limit)"
        >
          规则下一页
        </button>
      </div>
      <details class="inline-explanation">
        <summary>查看说明</summary>
        <p>类别支持 CATEGORY、MAIN_CLASS、SUB_CLASS、LIPID_CLASS；较具体规则覆盖同项的通用规则。</p>
      </details>
    </details>
  </fieldset>
</template>
