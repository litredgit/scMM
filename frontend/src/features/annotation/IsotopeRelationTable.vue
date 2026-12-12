<script setup lang="ts">
import PlotView from '../../components/PlotView.vue'
import type { Figure } from '../../api/types'
import type { LipidResults } from './lipids'

defineProps<{
  busy: boolean
  quantitationAvailable?: boolean
  results: LipidResults
  relationSortOptions: Record<string, string>
  relationOffset: number
  limit: number
  isotopeError: string
  isotopeFigure?: Figure
  number: (value: unknown) => string
}>()

const relationSort = defineModel<string>('relationSort', { required: true })
const relationDescending = defineModel<boolean>('relationDescending', { required: true })
const expandedIsotopes = defineModel<string[]>('expandedIsotopes', { required: true })

const emit = defineEmits<{
  viewIsotope: [id: string]
  retryIsotope: []
  reviewRelation: [ids: unknown, status: 'accepted' | 'rejected' | 'pending']
  page: [delta: number]
}>()

function toggleExpanded(id: string) {
  expandedIsotopes.value = expandedIsotopes.value.includes(id)
    ? expandedIsotopes.value.filter((item) => item !== id)
    : [...expandedIsotopes.value, id]
}
</script>

<template>
  <details class="isotope-table" open>
    <summary>完整天然同位素关系</summary>
    <div class="field-grid table-sorting">
      <label
        >排序条件<select v-model="relationSort" aria-label="同位素关系排序条件" :disabled="busy">
          <option
            v-for="(title, key) in relationSortOptions"
            :key="key"
            :value="key"
            :disabled="key === 'intensity' && !quantitationAvailable"
          >
            {{ title }}
          </option>
        </select></label
      >
      <label
        >排序方向<select
          v-model="relationDescending"
          aria-label="同位素关系排序方向"
          :disabled="busy"
        >
          <option :value="false">升序</option>
          <option :value="true">降序</option>
        </select></label
      >
    </div>
    <div class="data-table">
      <table>
        <thead>
          <tr>
            <th>母峰 → 子峰</th>
            <th>母峰 m/z</th>
            <th>子峰实测 / 预测 m/z</th>
            <th>来源注释</th>
            <th>阶数</th>
            <th>样本</th>
            <th>ppm</th>
            <th>理论比例</th>
            <th>实测比例</th>
            <th>有效细胞</th>
            <th>自动命中</th>
            <th>人工状态</th>
            <th>核对</th>
          </tr>
        </thead>
        <tbody>
          <template
            v-for="group in results.isotope_groups?.rows ??
            results.isotopes.rows.map((row) => [row])"
            :key="String(group[0]?.relation_id)"
          >
            <tr
              v-for="row in expandedIsotopes.includes(String(group[0]?.relation_id))
                ? group
                : group.slice(0, 1)"
              :key="String(row.relation_id)"
            >
              <td>
                {{ row.parent_feature_id }} → {{ row.isotope_feature_id
                }}<button
                  class="preview"
                  :disabled="busy"
                  @click="emit('viewIsotope', String(row.relation_id))"
                >
                  查看截谱
                </button>
              </td>
              <td>{{ Number(row.parent_mz).toFixed(4) }}</td>
              <td>
                {{ Number(row.isotope_mz).toFixed(4) }} /
                {{ Number(row.predicted_mz).toFixed(4) }}
              </td>
              <td>
                {{ row.species || row.name }} {{ row.adduct }}
                <button
                  v-if="row === group[0] && group.length > 1"
                  class="text-button"
                  :aria-expanded="expandedIsotopes.includes(String(row.relation_id))"
                  @click="toggleExpanded(String(row.relation_id))"
                >
                  {{ group.length }} 条来源
                </button>
                <small v-if="expandedIsotopes.includes(String(group[0]?.relation_id))"
                  >{{ row.name }} · {{ row.database_id }}</small
                >
              </td>
              <td>M+{{ row.order }}</td>
              <td>{{ row.sample_name ?? row.sample }}</td>
              <td>{{ number(row.ppm_error) }}</td>
              <td>{{ number(row.theoretical_ratio) }}</td>
              <td>{{ number(row.observed_ratio) }}</td>
              <td>{{ row.valid_cells }}</td>
              <td>{{ row.matched ? '命中' : '未通过' }}</td>
              <td>
                {{
                  !expandedIsotopes.includes(String(group[0]?.relation_id)) &&
                  group.some((member) => member.review !== row.review)
                    ? '状态不一致'
                    : row.review === 'accepted'
                      ? '接受'
                      : row.review === 'rejected'
                        ? '否定'
                        : '待核对'
                }}
              </td>
              <td>
                <div class="lipid-review">
                  <button
                    :disabled="busy"
                    @click="
                      emit(
                        'reviewRelation',
                        expandedIsotopes.includes(String(group[0]?.relation_id)) ||
                          group.length === 1
                          ? row.relation_id
                          : group.map((member) => member.relation_id),
                        'accepted',
                      )
                    "
                  >
                    接受</button
                  ><button
                    :disabled="busy"
                    @click="
                      emit(
                        'reviewRelation',
                        expandedIsotopes.includes(String(group[0]?.relation_id)) ||
                          group.length === 1
                          ? row.relation_id
                          : group.map((member) => member.relation_id),
                        'rejected',
                      )
                    "
                  >
                    否定</button
                  ><button
                    :disabled="busy"
                    @click="
                      emit(
                        'reviewRelation',
                        expandedIsotopes.includes(String(group[0]?.relation_id)) ||
                          group.length === 1
                          ? row.relation_id
                          : group.map((member) => member.relation_id),
                        'pending',
                      )
                    "
                  >
                    待核对
                  </button>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      <p v-if="isotopeError" role="alert">
        {{ isotopeError }}
        <button class="preview" @click="emit('retryIsotope')">重试读取截谱</button>
      </p>
      <template v-if="isotopeFigure">
        <p class="muted">红点＝当前实测子峰 · 紫色虚线＝理论同位素 · 边框＝审核状态</p>
        <PlotView :figure="isotopeFigure" name="isotope-local-spectrum" />
      </template>
      <p
        v-if="!(results.isotope_groups?.rows.length ?? results.isotopes.rows.length)"
        class="muted"
      >
        暂无质量匹配的同位素关系。
      </p>
    </div>
    <div class="actions">
      <button :disabled="busy || relationOffset === 0" @click="emit('page', -1)">关系上一页</button
      ><span v-if="(results.isotope_groups?.rows.length ?? results.isotopes.rows.length) > 0">
        {{ relationOffset + 1 }}–{{
          relationOffset + (results.isotope_groups?.rows.length ?? results.isotopes.rows.length)
        }}
        / {{ results.isotope_groups?.total ?? results.isotopes.total }} </span
      ><span v-else>0 / {{ results.isotope_groups?.total ?? results.isotopes.total }}</span
      ><button
        :disabled="
          busy ||
          relationOffset + limit >= (results.isotope_groups?.total ?? results.isotopes.total)
        "
        @click="emit('page', 1)"
      >
        关系下一页
      </button>
    </div>
  </details>
</template>
