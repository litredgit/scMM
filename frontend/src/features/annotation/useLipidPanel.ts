import { useLipidRules } from './useLipidRules'
import { useViewState } from '../../api/viewState'
import { useReadScope } from '../../api/readScope'
import { useWorkspaceReads } from '../../api/workspaceReads'
import type { Figure } from '../../api/types'
import { computed, onActivated, reactive, ref, watch, type Ref, shallowRef } from 'vue'
import { useWorkspace } from '../../stores/workspace'
import { useAuth } from '../../stores/auth'
import { workspaceBlob, saveBlob } from '../../api/workspaceDownload'
import { openMatrixCsv, openWorkspaceCsv } from '../../api/csvExport'
import type { LipidInfo, LipidResults, LipidRules } from './lipids'

export function useLipidPanel(
  source: Readonly<Ref<string>>,
  sourceIdentity: Readonly<Ref<string>>,
  grouping: () => string,
) {
  const store = useWorkspace()
  const auth = useAuth()
  const info = ref<LipidInfo>()
  const limit = 50
  const {
    rules,
    imported,
    preset,
    presetName,
    ruleOffset,
    rulesTable,
    importFile,
    choosePreset,
    savePreset,
    applyRules,
    template,
  } = useLipidRules(
    store,
    info,
    () => version.value,
    () => source.value,
    () => loadResults(),
    limit,
  )
  const results = ref<LipidResults>()
  const isotopeFigure = shallowRef<Figure>()
  const isotopeId = ref('')
  const version = ref('')
  const isotopeReads = useWorkspaceReads(() => [
    sourceIdentity.value,
    version.value,
    isotopeId.value,
  ])
  const { error: isotopeError } = isotopeReads
  async function viewIsotope(id: string) {
    isotopeId.value = id
    isotopeFigure.value = undefined
    const result = await isotopeReads.run((read) =>
      read<{ value: Figure }>('/lipids/isotope-spectrum', {
        source: source.value,
        version: version.value,
        relation_id: id,
      }),
    )
    if (result) isotopeFigure.value = result.value
  }
  function retryIsotope() {
    if (isotopeId.value) void viewIsotope(isotopeId.value)
  }
  const label = ref('')
  const feature = ref('')
  const selection = ref<string[]>([])
  const annotationName = ref('')
  const syncRelated = ref(true)
  const offset = ref(0)
  const featureOffset = ref(0)
  const relationOffset = ref(0)
  const candidateSort = ref('recommended'),
    candidateDescending = ref(false)
  const relationSort = ref('recommended'),
    relationDescending = ref(false)
  const candidateSortOptions = {
    recommended: '规则推荐顺序',
    intensity: '实测平均强度',
    chain_length: '总链长',
    query_mz: '实测 m/z',
    theoretical_mz: '理论 m/z',
    name: '物质名',
    CATEGORY: '类别',
    MAIN_CLASS: '主类',
    SUB_CLASS: '子类',
    database_id: '数据库 ID',
    adduct: '加合物',
    abs_ppm_error: '绝对 ppm 误差',
    ppm_error: '带符号 ppm 误差',
    ppm_band: 'ppm 档',
    network_level: '网络支持',
    class_score: '类别分',
    adduct_score: '加合物分',
    rule_score: '规则分',
  }
  const relationSortOptions = {
    recommended: '原始证据顺序',
    intensity: '样本内子峰平均强度',
    chain_length: '总链长',
    parent_mz: '母峰 m/z',
    isotope_mz: '子峰 m/z',
    order: '同位素阶数',
    sample: '样本',
    abs_ppm_error: '绝对 ppm 误差',
    ppm_error: '带符号 ppm 误差',
    theoretical_ratio: '理论比例',
    observed_ratio: '实测比例',
    valid_cells: '有效细胞数',
    matched: '自动命中',
    review: '人工状态',
  }
  watch(
    candidateSort,
    (value) => {
      if (value === 'intensity') candidateDescending.value = true
    },
    { flush: 'sync' },
  )
  watch(
    relationSort,
    (value) => {
      if (value === 'intensity') relationDescending.value = true
    },
    { flush: 'sync' },
  )
  const sorting = computed(() => ({
    candidate_sort: candidateSort.value,
    candidate_descending: candidateDescending.value,
    relation_sort: relationSort.value,
    relation_descending: relationDescending.value,
  }))
  watch(sorting, () => void loadResults(true))
  const positiveDefaults = ['[M+H]+', '[M+Na]+', '[M+K]+', '[M+NH4]+']
  const options = reactive({
    mass_only: false,
    database: '',
    databases: [] as string[],
    polarity: 'pos',
    adducts: [...positiveDefaults],
    annotation_ppm: 10,
    isotope_ppm: 10,
    max_isotope_order: 3,
    isotope_tolerance: 0.2,
    min_valid_cells: 20,
    intensity_layer: '',
    resolution: 35000,
    network: {
      method: 'spearman',
      support_all: 0.8,
      support_joint: 0.7,
      min_joint_cells: 30,
      plot_threshold: 0.7,
      consensus_fraction: 2 / 3,
      min_support_samples: 2,
      condition_field: '',
      samples: [] as string[],
      conditions: [] as string[],
      molecule_layer: 'total',
    },
  })
  const defaultFilters = () => ({
    query: '',
    category: '',
    main_class: '',
    sub_class: '',
    candidates: 'all',
    isotopes: 'all',
    review: 'all',
    adduct_mode: 'all',
    adducts: [] as string[],
    include_unannotated: true,
  })
  const filters = reactive(defaultFilters())
  const appliedFilters = reactive(defaultFilters())
  let restoringFilters = false
  function serializeFilters(sourceFilters: ReturnType<typeof defaultFilters>) {
    return {
      ...sourceFilters,
      adducts: sourceFilters.adduct_mode === 'specified' ? [...sourceFilters.adducts] : [],
    }
  }
  function commitFilters(sourceFilters = filters) {
    Object.assign(appliedFilters, defaultFilters(), JSON.parse(JSON.stringify(sourceFilters)))
  }
  watch(
    version,
    () => {
      isotopeId.value = ''
      isotopeFigure.value = undefined
      restoringFilters = true
      Object.assign(filters, defaultFilters())
      commitFilters(defaultFilters())
      restoringFilters = false
    },
    { flush: 'sync' },
  )
  watch(
    () => filters.category,
    () => {
      if (restoringFilters) return
      filters.main_class = ''
      filters.sub_class = ''
    },
  )
  watch(
    () => filters.main_class,
    () => {
      if (restoringFilters) return
      filters.sub_class = ''
    },
  )
  function classificationChoices(field: string) {
    const tree = results.value?.classification_tree ?? []
    return [
      ...new Set(
        tree
          .filter(
            (row) =>
              (field === 'CATEGORY' || !filters.category || row.CATEGORY === filters.category) &&
              (field !== 'SUB_CLASS' ||
                !filters.main_class ||
                row.MAIN_CLASS === filters.main_class),
          )
          .map((row) => row[field]!)
          .filter(Boolean),
      ),
    ].sort()
  }
  const validVersion = computed(
    () => info.value?.versions.find((v) => v.id === version.value)?.valid ?? false,
  )
  const infoReads = useReadScope(
    () => [store.current?.workspace_id, store.project?.path, source.value, sourceIdentity.value],
    () => void refresh(),
  )
  let generation = 0
  let queryGeneration = 0
  let restoredVersion = ''
  const resultLoading = ref(false)
  const resultFeature = ref('')

  async function refresh(reset = false) {
    const token = ++generation
    const ticket = infoReads.begin()
    const accept = () => ticket() && token === generation
    const workspace = store.current?.workspace_id
    const value = await store.read<LipidInfo>(
      `/lipids?source=${encodeURIComponent(source.value)}`,
      undefined,
      accept,
    )
    if (!value || !accept() || workspace !== store.current?.workspace_id) return
    info.value = value
    if (reset) {
      version.value = value.active
      options.intensity_layer = value.default_layer
      options.mass_only = value.quantitation_available === false || !value.layers.length
      options.resolution = value.resolution ?? 35000
      options.database =
        value.database.files[0]?.filename ??
        value.database.presets?.find((p) => p.available)?.id ??
        ''
      imported.value = false
      rules.value = { schema_version: 1, name: '', rules: [] }
      results.value = undefined
      restoredVersion = ''
    }
  }
  watch(
    [() => store.project?.path, sourceIdentity],
    async ([project, identity], previous) => {
      results.value = undefined
      info.value = undefined
      version.value = ''
      isotopeId.value = ''
      isotopeFigure.value = undefined
      options.polarity = 'pos'
      options.adducts = [...positiveDefaults]
      options.databases = []
      options.database = ''
      Object.assign(filters, defaultFilters())
      if (previous?.[0] && (previous[0] !== project || previous[1] !== identity)) feature.value = ''
      if (!source.value) return
      await refresh(true)
      if (version.value && validVersion.value) {
        const notice = store.notice
        if (await loadResults(true)) store.notice = notice
      }
    },
    { immediate: true },
  )
  onActivated(async () => {
    if (!source.value || !info.value) return
    await refresh()
    await loadResults()
  })
  function compatibleDatabase(id: string) {
    const supported = info.value?.database.presets?.find((entry) => entry.id === id)?.polarities
    return options.polarity === 'both' || !supported || supported.includes(options.polarity)
  }
  watch(
    () => options.polarity,
    () => {
      const negatives = Object.entries(info.value?.adducts ?? {})
        .filter(([, spec]) => spec.polarity === 'neg')
        .map(([name]) => name)
      options.adducts =
        options.polarity === 'pos'
          ? [...positiveDefaults]
          : options.polarity === 'neg'
            ? negatives
            : [...positiveDefaults, ...negatives]
      options.databases = options.databases.filter(compatibleDatabase)
    },
    { flush: 'sync' },
  )

  async function prepare() {
    const value = await store.command('/lipids/database')
    if (!value) return
    await refresh()
    options.database = info.value?.database.files[0]?.filename ?? ''
    if (!store.error) store.notice = '本地脂质数据库已校验。'
  }
  async function loadResults(reset = false): Promise<boolean> {
    if (!version.value || !validVersion.value) return false
    if (
      info.value?.versions.find((v) => v.id === version.value)?.mass_only &&
      appliedFilters.adduct_mode === 'strongest'
    ) {
      filters.adduct_mode = 'all'
      appliedFilters.adduct_mode = 'all'
    }
    if (reset) {
      offset.value = 0
      featureOffset.value = 0
      relationOffset.value = 0
    }
    const token = ++queryGeneration
    const workspace = store.current?.workspace_id
    const selectedVersion = version.value
    const selectedFeature = feature.value
    const selectedSource = sourceIdentity.value
    const current = () =>
      token === queryGeneration &&
      workspace === store.current?.workspace_id &&
      selectedSource === sourceIdentity.value &&
      selectedVersion === version.value &&
      selectedFeature === feature.value
    resultLoading.value = true
    const value = await store.read<LipidResults>(
      '/lipids/query',
      {
        revision: store.current?.revision,
        source: source.value,
        version: selectedVersion,
        filters: serializeFilters(appliedFilters),
        feature_id: feature.value,
        offset: offset.value,
        feature_offset: featureOffset.value,
        relation_offset: relationOffset.value,
        sorting: sorting.value,
        limit,
      },
      current,
    )
    if (token === queryGeneration) resultLoading.value = false
    if (!value || !current()) return false
    if (restoredVersion !== selectedVersion) {
      restoredVersion = selectedVersion
      const params = value.parameters
      if (params.polarity === 'pos' || params.polarity === 'neg' || params.polarity === 'both')
        options.polarity = params.polarity
      if (typeof params.database === 'string') options.database = params.database
      options.databases = Array.isArray(params.databases)
        ? params.databases.filter(
            (id): id is string => typeof id === 'string' && compatibleDatabase(id),
          )
        : []
      if (Array.isArray(params.adducts)) {
        options.adducts = params.adducts.filter((id): id is string => {
          if (typeof id !== 'string') return false
          const spec = info.value?.adducts[id]
          return !!spec && (options.polarity === 'both' || options.polarity === spec.polarity)
        })
      }
      if (value.chart_filters && Object.keys(value.chart_filters).length) {
        restoringFilters = true
        try {
          Object.assign(filters, value.chart_filters)
          commitFilters(filters)
        } finally {
          void Promise.resolve().then(() => {
            restoringFilters = false
          })
        }
        return await loadResults(true)
      }
    }
    results.value = value
    resultFeature.value = selectedFeature
    if (!imported.value) rules.value = value.rules
    selection.value =
      feature.value in value.selected ? [...value.selected[feature.value]!] : [...value.suggested]
    annotationName.value = value.annotation_names?.[feature.value] ?? ''
    return true
  }
  async function run() {
    const result = await store.mutate(
      '/lipids/run',
      {
        source: source.value,
        options: { ...options, resolution: options.mass_only ? null : options.resolution },
        rules: rules.value,
        label: label.value,
      },
      'POST',
      '',
    )
    if (!result) return
    await refresh()
    version.value = info.value?.active ?? ''
    imported.value = false
    if (await loadResults(true)) store.notice = '注释与同位素版本已生成；矩阵强度和特征保留。'
    return true
  }
  async function activate() {
    const value = await store.mutate(
      '/lipids/activate',
      { source: source.value, version: version.value },
      'POST',
      '',
    )
    if (value) {
      await refresh()
      if (version.value) {
        if (await loadResults(true)) store.notice = '已切换注释版本。'
      } else {
        results.value = undefined
        if (!store.error) store.notice = '已切回未注释状态。'
      }
    }
  }
  async function selectFeature(id: string) {
    featureOffset.value = 0
    if (feature.value === id) await loadResults(true)
    else feature.value = id
  }
  watch(feature, () => {
    featureOffset.value = 0
    void loadResults(true)
  })
  async function changeVersion() {
    imported.value = false
    if (!validVersion.value) results.value = undefined
    await loadResults(true)
  }
  async function applyFilters() {
    commitFilters()
    await loadResults(true)
  }
  async function saveSelection(auto = false, exclude = false) {
    const value = await store.mutate(
      '/lipids/review',
      {
        source: source.value,
        version: version.value,
        feature_id: feature.value,
        candidate_ids: auto ? null : exclude ? [] : selection.value,
        annotation_name: auto || exclude ? '' : annotationName.value,
        sync_related: !exclude && syncRelated.value,
      },
      'POST',
      '',
    )
    if (value && (await loadResults()))
      store.notice = auto
        ? '已恢复规则推荐。'
        : exclude
          ? '已排除当前峰的候选。'
          : '人工指定已保存。'
  }
  async function reviewRelation(id: unknown, review: string) {
    const value = await store.mutate('/lipids/review', {
      source: source.value,
      grouping: grouping(),
      version: version.value,
      ...(Array.isArray(id) ? { relation_ids: id.map(String) } : { relation_id: id }),
      review,
    })
    if (value) {
      await refresh()
      if (await loadResults()) store.notice = '同位素核对已保存。'
      retryIsotope()
    }
  }
  async function pageCandidates(step: number) {
    offset.value = Math.max(0, offset.value + step * limit)
    await loadResults()
  }
  async function pageRelations(step: number) {
    relationOffset.value = Math.max(0, relationOffset.value + step * limit)
    await loadResults()
  }

  async function download(kind: string) {
    if (!store.current || !version.value) return
    const workspace = store.current.workspace_id
    const revision = store.current.revision
    const body = JSON.parse(
      JSON.stringify({
        revision,
        source: source.value,
        version: version.value,
        filters: serializeFilters(appliedFilters),
        kind,
        sorting: sorting.value,
      }),
    )
    const isCurrent = () =>
      store.current?.workspace_id === workspace &&
      store.current?.revision === revision &&
      version.value === body.version &&
      source.value === body.source
    const filename = `lipid-${kind}.${kind === 'rules' ? 'json' : 'csv'}`
    if (kind === 'matrix') {
      openMatrixCsv(
        filename,
        { workspace, method: 'POST', body, isCurrent },
        () => '/lipids/export',
      )
      return
    }
    if (kind !== 'rules') {
      openWorkspaceCsv(filename, '/lipids/export', { workspace, method: 'POST', body, isCurrent })
      return
    }
    await store.run(
      async (scope) => {
        const blob = await workspaceBlob('/lipids/export', {
          workspace,
          method: 'POST',
          body,
          isCurrent: () => scope.isCurrent() && isCurrent(),
        })
        saveBlob(blob, filename)
      },
      '',
      { label: '导出脂质分析结果', phase: 'downloading' },
    )
  }
  function number(value: unknown) {
    return typeof value === 'number' ? value.toPrecision(6) : '—'
  }
  useViewState('lipids', {
    version,
    label,
    feature,
    selection,
    annotationName,
    syncRelated,
    offset,
    relationOffset,
    candidateSort,
    candidateDescending,
    relationSort,
    relationDescending,
  })

  return {
    store,
    auth,
    info,
    results,
    resultLoading,
    resultFeature,
    isotopeFigure,
    isotopeError,
    retryIsotope,
    rules,
    imported,
    preset,
    presetName,
    version,
    label,
    feature,
    selection,
    annotationName,
    syncRelated,
    offset,
    relationOffset,
    ruleOffset,
    candidateSort,
    relationSort,
    candidateSortOptions,
    relationSortOptions,
    sorting,
    limit,
    options,
    filters,
    appliedFilters,
    serializeFilters,
    rulesTable,
    validVersion,
    viewIsotope,
    classificationChoices,
    prepare,
    loadResults,
    run,
    importFile,
    choosePreset,
    savePreset,
    applyRules,
    activate,
    selectFeature,
    changeVersion,
    applyFilters,
    saveSelection,
    reviewRelation,
    pageCandidates,
    pageRelations,
    download,
    template,
    number,
    candidateDescending,
    relationDescending,
  }
}
