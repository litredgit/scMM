<script setup lang="ts">
import type { AnalysisInfo } from '../../api/types'
import { displayName } from '../../help/labels'

export interface BatchCorrectionState {
  method: string
  batch_key: string
  layer: string
  reference: string
  scale: boolean
  covariates: string[]
}

const correction = defineModel<BatchCorrectionState>({ required: true })
defineProps<{
  busy: boolean
  info?: AnalysisInfo
}>()
</script>

<template>
  <label
    ><FieldLabel name="校正方法" /><select v-model="correction.method" :disabled="busy">
      <option value="linear">线性模型</option>
      <option value="location_scale">位置与尺度</option>
      <option value="combat">ComBat</option>
    </select></label
  >
  <label
    ><FieldLabel name="批次列" /><select v-model="correction.batch_key" :disabled="busy">
      <option value="">选择批次列</option>
      <option v-for="(_, key) in info?.observations" :key="key" :value="key">
        {{ displayName(String(key)) }}
      </option>
    </select></label
  >
  <label
    ><FieldLabel name="输入强度层" /><select v-model="correction.layer" :disabled="busy">
      <option value="">当前矩阵</option>
      <option v-for="key in info?.layers ?? []" :key="key" :value="key">
        {{ displayName(key) }}
      </option>
    </select></label
  >
  <template v-if="correction.method === 'location_scale'">
    <label
      ><FieldLabel name="参考批次" /><select v-model="correction.reference" :disabled="busy">
        <option value="">全体观测</option>
        <option
          v-for="key in (info?.observations[correction.batch_key] ?? []).filter(Boolean)"
          :key="key"
        >
          {{ key }}
        </option>
      </select></label
    >
    <label class="inline-check">
      <input v-model="correction.scale" type="checkbox" :disabled="busy" />同时调整尺度
    </label>
  </template>
  <div v-else class="field">
    <span>需要保留的协变量（已选 {{ correction.covariates.length }}）</span>
    <div class="check-list" style="max-height: 120px; overflow: auto">
      <label v-for="(_, key) in info?.observations" :key="key" class="inline-check">
        <input
          type="checkbox"
          :value="key"
          v-model="correction.covariates"
          :disabled="busy || key === correction.batch_key"
        />
        <span>{{ displayName(String(key)) }}</span>
      </label>
    </div>
  </div>
</template>
