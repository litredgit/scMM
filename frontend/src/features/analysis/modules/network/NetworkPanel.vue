<script setup lang="ts">
import CalculationPanel from '../../components/CalculationPanel.vue'
import OperationFeedback from '../../../../components/OperationFeedback.vue'
import { displayName } from '../../../../help/labels'
import { useAnalysisContext } from '../../composables/useAnalysisContext'
import PlotView from '../../../../components/PlotView.vue'
import ResultTable from '../../components/ResultTable.vue'
const { network, legend, store, info, tab, figures, has, execute, loadWithPlot } =
  useAnalysisContext()
</script>
<template>
  <div class="card analysis-module-split">
    <CalculationPanel :has-result="!!figures.network_plot">
      <h2>特征相关网络</h2>
      <div class="field-grid">
        <label
          ><FieldLabel name="强度层" help-key="layer" /><select
            aria-label="layer"
            v-model="network.layer"
            :disabled="store.busy"
          >
            <option :value="null">当前矩阵</option>
            <option v-for="v in info?.layers" :key="v" :value="v">{{ displayName(v) }}</option>
          </select></label
        >
        <label
          ><FieldLabel name="相关系数" help-key="network_method" /><select
            aria-label="network_method"
            v-model="network.method"
            :disabled="store.busy"
          >
            <option value="pearson">Pearson 相关</option>
            <option value="spearman">Spearman 秩相关</option>
            <option value="kendall">Kendall τ 相关</option>
          </select></label
        ><label
          ><FieldLabel name="最小绝对相关系数" help-key="network_threshold" /><input
            aria-label="network_threshold"
            v-model.number="network.min_abs_correlation"
            type="number"
            min="0"
            max="1"
            step="any"
            :disabled="store.busy" /></label
        ><label
          ><FieldLabel name="最大特征数" help-key="network_top_features" /><input
            aria-label="network_top_features"
            v-model.number="network.top_features"
            type="number"
            min="1"
            max="1000"
            :disabled="store.busy"
        /></label>
      </div>
      <div class="actions">
        <button class="primary" :disabled="store.busy" @click="execute('network', { ...network })">
          计算相关网络</button
        ><button
          v-if="has('network')"
          :disabled="store.busy"
          @click="loadWithPlot('network', 'network_plot')"
        >
          读取相关网络
        </button>
      </div>
      <OperationFeedback :labels="['相关网络', '绘制图形']" />
    </CalculationPanel>
    <section class="analysis-visualization">
      <PlotView
        v-if="figures.network_plot && tab === 'network'"
        :figure="figures.network_plot"
        :legend="legend"
        name="network"
      /><ResultTable v-if="has('network')" name="network" />
      <p v-else-if="!figures.network_plot" class="empty-state muted">
        设置相关阈值与特征上限后点击「计算相关网络」。
      </p>
    </section>
  </div>
</template>
