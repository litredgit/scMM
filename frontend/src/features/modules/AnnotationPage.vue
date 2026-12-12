<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AnnotationHeader from '../annotation/AnnotationHeader.vue'
import MethodPanel from '../methods/MethodPanel.vue'
import { useAnnotationSource } from '../annotation/useAnnotationSource'
import LipidPanel from '../annotation/LipidPanel.vue'
import IonRelationReview from '../ions/IonRelationReview.vue'
import IonCompoundSearch from '../ions/IonCompoundSearch.vue'
import CompoundSourcePanel from '../ions/CompoundSourcePanel.vue'
import { useWorkspace } from '../../stores/workspace'
const store = useWorkspace()
const { source, sourceId, sources, selectedTarget, selectTarget } = useAnnotationSource()
const route = useRoute()
let followedTarget = ''
watch(
  () => [route.path, route.query.source, route.query.feature, sources.value] as const,
  ([path, id, feature, available]) => {
    if (path !== '/annotation' || typeof feature !== 'string') {
      followedTarget = ''
      return
    }
    const measured = available.find((entry) => entry.id === id)
    const signature = JSON.stringify([store.project?.path, id, feature])
    if (!measured || followedTarget === signature) return
    followedTarget = signature
    sourceId.value = measured.id
    selectTarget({
      source: measured.id,
      sourceIdentity: measured.identity,
      kind: 'feature',
      id: feature,
      featureId: feature,
    })
  },
  { immediate: true },
)
const groupsOpen = ref(false)
const groupsMounted = ref(false)
const annotationRun = ref(0)
function toggleGroups() {
  groupsMounted.value = true
  groupsOpen.value = !groupsOpen.value
}
</script>

<template>
  <section class="module-home">
    <MethodPanel v-if="source" kind="annotation" :source="source.id" @completed="annotationRun++" />
    <LipidPanel
      v-if="source"
      :source="source"
      :refresh-signal="annotationRun"
      :groups-open="groupsOpen"
      @close-groups="groupsOpen = false"
    >
      <template #grouping-action>
        <button
          :aria-expanded="groupsOpen"
          :disabled="!source.quantitation_available"
          :title="source.quantitation_available ? '' : '需要测量定量矩阵'"
          @click="toggleGroups"
        >
          {{ groupsOpen ? '收起离子关系设置' : '生成离子关系' }}
        </button>
      </template>
      <template #grouping-settings>
        <IonRelationReview
          v-if="groupsMounted"
          v-show="groupsOpen"
          :active="groupsOpen"
          :focus-feature="
            selectedTarget?.featureId ??
            (selectedTarget?.kind === 'feature' ? selectedTarget.id : '')
          "
        />
      </template>
      <template #group-search>
        <details v-if="source.id !== 'current'">
          <summary>使用本地化合物库</summary>
          <IonCompoundSearch />
        </details>
      </template>
      <template #group-relations>
        <button :disabled="!source.quantitation_available" @click="toggleGroups">
          {{ groupsOpen ? '收起离子组审核' : '查看离子组审核' }}
        </button>
      </template>
    </LipidPanel>
    <template v-else>
      <AnnotationHeader title="候选与关系审核" />
      <section class="card">
        <button class="preview" disabled title="当前缺少可用的实测 m/z 来源">查看完整谱图</button>
        <p>
          完整谱图需要独立 m/z 特征表或可访问的测量根。仅有源 L2 时可在定量视图核对 EC
          和代表离子映射。
        </p>
      </section>
      <CompoundSourcePanel v-if="store.project" />
    </template>
  </section>
</template>
