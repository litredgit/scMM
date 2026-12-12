import type { DataTable } from '../../api/types'

export interface LipidRules {
  schema_version: number
  name: string
  rules: Record<string, unknown>[]
}
export interface LipidInfo {
  quantitation_available?: boolean
  database: {
    directory: string
    files: { filename: string; bytes: number }[]
    available: boolean
    error?: string
    presets?: {
      id: string
      label: string
      available: boolean
      records: number
      source?: string
      ms2_status?: string
      description?: string
      polarities?: string[]
    }[]
  }
  adducts: Record<string, { polarity: string }>
  presets: Record<string, LipidRules>
  active: string
  grouping_versions?: string[]
  layers: string[]
  molecule_layers: string[]
  sample_field: string
  samples: string[]
  condition_fields: string[]
  condition_values: Record<string, string[]>
  default_layer: string
  resolution: number
  versions: {
    id: string
    label: string
    created_at: string
    valid: boolean
    candidates: number
    isotope_matches: number
    mass_only?: boolean
    polarity?: string
  }[]
}
export interface CandidateGroup {
  group_key: string
  label: string
  chain_length?: number | null
  feature_id: string
  formula: string
  adduct: string
  query_mz?: number
  theoretical_mz?: number
  ppm_error?: number
  abs_ppm_error?: number
  ppm_band?: string
  CATEGORY?: string
  MAIN_CLASS?: string
  SUB_CLASS?: string
  database_filename?: string
  ms2_status?: string
  top_ranked?: boolean
  scored?: boolean
  class_score?: number
  adduct_score?: number
  rule_score?: number
  score_evidence?: string
  network_level?: number
  network_inconsistent?: boolean
  network_samples?: string[]
  network_relations?: string[]
  candidate_ids: string[]
  member_count: number
  rows: Record<string, unknown>[]
}
export interface LipidResults {
  candidate_groups?: CandidateGroup[]
  candidate_group_total?: number
  feature_candidate_groups?: CandidateGroup[]
  feature_candidate_group_total?: number
  version: string
  review_revision?: number
  parameters: Record<string, unknown>
  rules: LipidRules
  database: { filename: string; sha256: string; records: number }
  intensity_layer: string
  isotope_groups?: { total: number; rows: Record<string, unknown>[][] }
  features: { id: string; mz: number; candidates: number; isotope: boolean; reviewed: boolean }[]
  candidates: DataTable
  feature_candidates: DataTable
  isotopes: DataTable
  selected: Record<string, string[]>
  annotation_names?: Record<string, string>
  suggested: string[]
  diagnostics: Record<string, unknown>[]
  audit?: Record<string, unknown>[]
  classification: Record<string, string[]>
  classification_tree: Record<string, string>[]
  chart_view?: Partial<LipidChartView>
  chart_filters?: Record<string, unknown>
  network_parameters?: Record<string, unknown>
  total_features: number
}

export function ms2Label(status: unknown): string {
  return (
    (
      {
        not_supplied: 'MS2: Not supplied',
        available: 'MS2: Available in database',
        matched: 'MS2: Matched',
        no_match: 'MS2: No match',
        unavailable: 'MS2: No spectrum in database',
        unknown: 'MS2: Unknown',
        mixed: 'MS2: Mixed (see candidates)',
      } as Record<string, string>
    )[String(status)] ?? 'MS2: Unknown'
  )
}

export function ms2UiLabel(status: unknown): string {
  return (
    (
      {
        not_supplied: 'MS2：未提供',
        available: 'MS2：库中有参考谱',
        matched: 'MS2：已匹配',
        no_match: 'MS2：未匹配',
        unavailable: 'MS2：库中无二级谱',
        unknown: 'MS2：未知',
        mixed: 'MS2：多候选混合（见明细）',
      } as Record<string, string>
    )[String(status)] ?? 'MS2：未知'
  )
}

export interface AnnotationSpectrum {
  spectrum_kind: 'feature_sticks' | 'raw_profile' | 'measured_profile'
  intensity_label: string
  intensity_missing: boolean
  relative_intensity_allowed?: boolean
  intensity_source: {
    layer: string
    aggregation: string
    sample: string
    quantitation_available: boolean
  }
  peaks: {
    feature_id: string
    mz: number
    intensity: number | null
    label: string
    role: 'selected' | 'isotope' | 'adduct' | 'unrelated'
    candidate_ids: string[]
    candidate_count?: number
    candidate_names?: string[]
    reviewed?: boolean
    review_state?: 'confirmed' | 'pending' | 'excluded'
    ms2_status: string
    annotations?: {
      candidate_id: string
      display_name: string
      name: string
      adduct: string
      isotope_order: number
      database_filename?: string
      database_id?: string
      ms2_status: string
      manual_group_assertion?: boolean
    }[]
  }[]
  relations: {
    id: string
    source: string
    target: string
    type: 'isotope' | 'adduct' | 'charge' | 'multimer' | 'neutral_loss' | 'fragment_form'
    review: string
    matched?: boolean
    candidate_ids: string[]
    sample?: string
    name?: string
    species?: string
    adduct?: string
    shared_review?: string
    origin?: string
    left_species?: string
    right_species?: string
    ppm_error?: number
  }[]
  selected_feature_id: string
  linked_feature_ids: string[]
  confirmed_linked_feature_ids?: string[]
  version: string
  review_revision: number
  dataset_token: [string, number]
  database: { filename?: string; label?: string }
  review_conflicts: unknown[]
}

export interface LipidChartView {
  classification_level: string
  graph: string
  scope: string
  sign: string
  node_limit: number
  search: string
  category: string
  focus: string
}
export interface LipidNode {
  id: string
  feature_id: string
  mz: number
  label: string
  classification: string
  review?: string
  features?: string[]
}
export interface LipidEdge {
  source: string
  target: string
  sample: string
  rho_all: number
  rho_joint: number | null
  joint_cells: number
  joint_fraction: number
  sign: string
  relation_types: string[]
}
export interface LipidCharts {
  options: LipidChartView
  pie: {
    level: string
    denominator: number
    candidate_mode: string
    filters: Record<string, unknown>
    counts: { classification: string; count: number }[]
  }
  network: null | {
    kind: string
    layer: string
    method: string
    scope: string
    scopes: string[]
    nodes: LipidNode[]
    edges: LipidEdge[]
    total_nodes: number
    truncated: boolean
    molecule_nodes: LipidNode[]
    undetermined_features: string[]
    parameters: Record<string, unknown>
  }
  evidence?: Record<string, unknown>[]
}
