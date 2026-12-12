<script setup lang="ts">
import { ms2UiLabel, type CandidateGroup } from './lipids'

defineProps<{
  busy: boolean
  candidateGroups: CandidateGroup[]
  candidateGroupTotal: number
  offset: number
  limit: number
  number: (value: unknown) => string
}>()

const emit = defineEmits<{
  selectFeature: [id: string]
  page: [delta: number]
}>()
</script>

<template>
  <div>
    <div class="data-table candidate-table">
      <table>
        <thead>
          <tr>
            <th>特征 ID</th>
            <th>实测 m/z</th>
            <th>理论 m/z</th>
            <th>总组成 / 物质名</th>
            <th>当前数据库二级匹配</th>
            <th>主类</th>
            <th>数据库 ID</th>
            <th>分子式</th>
            <th>加合物</th>
            <th>
              <FieldLabel name="ppm_error" text="带符号误差，正数表示实测偏高，负数表示偏低。" />
            </th>
            <th>ppm 档</th>
            <th>网络支持</th>
            <th>类别分</th>
            <th>加合物分</th>
            <th>规则分</th>
            <th>排序证据</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="group in candidateGroups" :key="group.group_key">
            <td>
              <button class="text-button" @click="emit('selectFeature', group.feature_id)">
                {{ group.feature_id }}
              </button>
            </td>
            <td>{{ Number(group.query_mz).toFixed(4) }}</td>
            <td>
              {{ Number(group.theoretical_mz).toFixed(4)
              }}<HelpTip :text="String(group.theoretical_mz)" label="完整理论质量" />
            </td>
            <td>
              <strong>{{ group.label }}</strong>
              <details v-if="group.member_count > 1" class="inline-members">
                <summary>含 {{ group.member_count }} 条链长/异构条目</summary>
                <ul>
                  <li v-for="item in group.rows" :key="String(item.candidate_id)">
                    {{ item.name }} ({{ item.database_record_id || item.database_id }})
                  </li>
                </ul>
              </details>
            </td>
            <td>{{ ms2UiLabel(group.ms2_status) }}</td>
            <td>{{ group.MAIN_CLASS }}</td>
            <td>
              {{
                group.member_count > 1
                  ? `${group.rows[0]?.database_id ?? ''} 等 ${group.member_count} 项`
                  : group.rows[0]?.database_id
              }}
            </td>
            <td>{{ group.formula }}</td>
            <td>{{ group.adduct }}</td>
            <td>{{ number(group.ppm_error) }}</td>
            <td>{{ group.ppm_band }}</td>
            <td
              :title="
                [
                  '支持样本 ' +
                    (Array.isArray(group.network_samples) && group.network_samples.length
                      ? group.network_samples.join('、')
                      : '无'),
                  '关系 ' +
                    (Array.isArray(group.network_relations) && group.network_relations.length
                      ? group.network_relations
                          .map((relation) =>
                            relation === 'isotope'
                              ? '同位素'
                              : relation === 'adduct'
                                ? '加合物'
                                : relation,
                          )
                          .join('、')
                      : '无'),
                ].join(' · ')
              "
            >
              {{ ['无可用支持', '单样本支持', '同条件重复支持'][Number(group.network_level ?? 0)]
              }}{{ group.network_inconsistent ? ' · 重复不一致' : '' }}
            </td>
            <td>{{ group.class_score }}</td>
            <td>{{ group.adduct_score }}</td>
            <td>{{ group.scored ? group.rule_score : '未评分' }}</td>
            <td>
              {{ group.top_ranked ? '首档并列推荐' : '完整候选'
              }}<HelpTip :text="String(group.score_evidence)" label="评分明细" />
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="!candidateGroups.length" class="muted">没有符合筛选条件的候选。</p>
    </div>
    <div class="actions">
      <button :disabled="busy || offset === 0" @click="emit('page', -1)">候选上一页</button
      ><span
        >{{ candidateGroups.length ? offset + 1 : 0 }}–{{ offset + candidateGroups.length }} /
        {{ candidateGroupTotal }} 组</span
      ><button :disabled="busy || offset + limit >= candidateGroupTotal" @click="emit('page', 1)">
        候选下一页
      </button>
    </div>
  </div>
</template>

<style scoped>
.inline-members {
  margin-top: 2px;
  font-size: 0.76rem;
}
.inline-members ul {
  margin: 3px 0 0;
  padding-left: 16px;
}
.candidate-table {
  max-height: 370px;
  overflow: auto;
}
.candidate-table thead {
  position: sticky;
  top: 0;
  z-index: 1;
}
</style>
