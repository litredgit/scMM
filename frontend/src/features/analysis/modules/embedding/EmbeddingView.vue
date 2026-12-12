<script setup lang="ts">
import { computed } from 'vue'
import { displayName } from '../../../../help/labels'
import { useAnalysisContext } from '../../composables/useAnalysisContext'
import PlotView from '../../../../components/PlotView.vue'
import PlotColorOptions from '../../../../components/PlotColorOptions.vue'
import PlotScope from '../../components/PlotScope.vue'
import VisualDiagnostics from './VisualDiagnostics.vue'
defineProps<{ panel: string }>()
const {
  projection,
  embedding,
  colorSource,
  color,
  colorSettings,
  colorLayer,
  search,
  sort,
  descending,
  featureTotal,
  featureOffset,
  legend,
  store,
  info,
  tab,
  colors,
  figures,
  draw,
  plotScope,
  pageFeatures,
} = useAnalysisContext()
const continuous = computed(
  () =>
    colorSource.value === 'feature' ||
    (color.value.startsWith('obs:') &&
      !!info.value?.numeric_observations?.includes(color.value.slice(4))),
)
const scopeEdited = computed(() => {
  const meta = figures.value.embedding?.layout.meta as
    { parameters?: { scope?: unknown } } | undefined
  return (
    !!figures.value.embedding &&
    JSON.stringify(meta?.parameters?.scope) !== JSON.stringify(plotScope.value)
  )
})
</script>
<template>
  <div class="embedding-view">
    <div class="field-grid">
      <label
        ><FieldLabel name="查看嵌入" /><select
          aria-label="查看嵌入"
          v-model="embedding"
          :disabled="store.busy"
        >
          <option v-for="v in info?.embeddings" :key="v" :value="v">{{ displayName(v) }}</option>
        </select></label
      ><label
        ><FieldLabel name="着色来源" help-key="Color source" /><select
          aria-label="Color source"
          v-model="colorSource"
        >
          <option value="annotation">列标签</option>
          <option value="feature">特征强度</option>
          <option value="none">无</option>
        </select></label
      ><label v-if="colorSource !== 'none'"
        ><FieldLabel name="筛选" help-key="Search" /><input
          aria-label="Search"
          v-model="search"
          placeholder="筛选列标签 / feature / m/z" /></label
      ><template v-if="colorSource === 'feature'"
        ><label
          ><FieldLabel name="特征排序" help-key="Feature order" /><select
            aria-label="Feature order"
            v-model="sort"
          >
            <option
              v-for="v in ['mean', 'total', 'median', 'detection', 'mz', 'name']"
              :key="v"
              :value="v"
            >
              {{ displayName(v) }}
            </option>
          </select></label
        ><label
          ><FieldLabel name="排序方向" help-key="Descending" /><select
            aria-label="Descending"
            v-model="descending"
          >
            <option :value="true">降序</option>
            <option :value="false">升序</option>
          </select></label
        ></template
      ><label v-if="colorSource !== 'none'"
        ><FieldLabel name="着色对象" help-key="Color" /><select v-model="color" aria-label="Color">
          <option value="">无</option>
          <option v-if="color && !colors.some((c) => c.value === color)" :value="color">
            {{ color }}
          </option>
          <option v-for="v in colors" :key="v.value" :value="v.value">{{ v.label }}</option>
        </select></label
      >
    </div>
    <div class="actions">
      <button v-if="search" @click="search = ''">清除筛选</button
      ><template v-if="colorSource === 'feature'"
        ><span
          >{{ featureOffset + 1 }}–{{ Math.min(featureOffset + 200, featureTotal) }} /
          {{ featureTotal }} 特征</span
        ><button :disabled="featureOffset === 0" @click="pageFeatures(-200)">上一页特征</button
        ><button :disabled="featureOffset + 200 >= featureTotal" @click="pageFeatures(200)">
          下一页特征
        </button></template
      ><button :disabled="store.busy || !embedding" @click="draw('embedding')">更新嵌入图</button>
    </div>
    <details class="display-settings">
      <summary>高级显示 · 范围与坐标轴</summary>
      <PlotScope
        v-model="plotScope"
        :observations="info?.observations ?? {}"
        :disabled="store.busy"
      />
      <div class="field-grid">
        <label
          >显示维度<select v-model="projection.threeD">
            <option :value="false">二维</option>
            <option :value="true">三维</option>
          </select></label
        >
        <label v-for="axis in projection.threeD ? ['x', 'y', 'z'] : ['x', 'y']" :key="axis"
          >{{ axis.toUpperCase() }} 轴<input
            v-model.number="projection[axis as 'x' | 'y' | 'z']"
            type="number"
            min="1"
            :max="info?.embedding_dimensions?.[embedding] || 2"
        /></label>
      </div>
    </details>
    <details v-if="colorSource !== 'none' && color" class="display-settings">
      <summary>配色与强度变换</summary>
      <div class="field-grid">
        <label v-if="colorSource === 'feature'"
          >着色强度层
          <select v-model="colorLayer" :disabled="store.busy">
            <option value="">当前矩阵</option>
            <option v-for="layer in info?.layers ?? []" :key="layer" :value="layer">
              {{ displayName(layer) }}
            </option>
          </select>
        </label>
        <PlotColorOptions v-model="colorSettings" :continuous="continuous" />
      </div>
      <p v-if="continuous" class="muted">数值变换作用于点颜色，悬停可查看原值。</p>
    </details>
    <p v-if="scopeEdited" role="status">
      作图范围已编辑，点击“更新嵌入图”生效；当前图与下载仍使用上次成功的范围。
    </p>
    <p v-if="!embedding" class="empty-state">
      先运行降维，再选择嵌入查看图形；显示设置不会重新计算降维。
    </p>
    <PlotView
      v-if="figures.embedding && tab === panel"
      :figure="figures.embedding"
      :legend="legend"
      :name="embedding"
      view-key="analysis.embedding_plot"
    />
    <VisualDiagnostics :panel="panel" :embedding="embedding" />
    <details v-if="info?.embedding_variance?.[embedding]?.length" class="embedding-variance">
      <summary>主成分解释率</summary>
      <table>
        <thead>
          <tr>
            <th>主成分</th>
            <th>解释率</th>
            <th>累计解释率</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(value, i) in info.embedding_variance[embedding]" :key="i">
            <td>PC{{ i + 1 }}</td>
            <td>{{ (value * 100).toFixed(2) }}%</td>
            <td>
              {{
                (
                  info.embedding_variance[embedding]!.slice(0, i + 1).reduce((a, b) => a + b, 0) *
                  100
                ).toFixed(2)
              }}%
            </td>
          </tr>
        </tbody>
      </table>
    </details>
  </div>
</template>
