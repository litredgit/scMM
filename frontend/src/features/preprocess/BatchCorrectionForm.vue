<script setup lang="ts">
import type { AnalysisInfo } from '../../api/types'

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
    >校正方法<select v-model="correction.method" :disabled="busy">
      <option value="linear">线性模型</option>
      <option value="location_scale">位置与尺度</option>
      <option value="combat">ComBat</option>
    </select></label
  >
  <label
    >批次列<select v-model="correction.batch_key" :disabled="busy">
      <option value="">选择批次列</option>
      <option v-for="(_, key) in info?.observations" :key="key">{{ key }}</option>
    </select></label
  >
  <label
    >输入强度层<select v-model="correction.layer" :disabled="busy">
      <option value="">当前矩阵</option>
      <option v-for="key in info?.layers ?? []" :key="key">{{ key }}</option>
    </select></label
  >
  <template v-if="correction.method === 'location_scale'">
    <label
      >参考批次<select v-model="correction.reference" :disabled="busy">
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
  <label v-else
    >需要保留的协变量<select v-model="correction.covariates" multiple :disabled="busy">
      <option
        v-for="(_, key) in info?.observations"
        :key="key"
        :disabled="key === correction.batch_key"
      >
        {{ key }}
      </option>
    </select></label
  >
</template>
