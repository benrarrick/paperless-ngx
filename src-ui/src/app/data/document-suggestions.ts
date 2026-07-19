export type AIAnalysisStatus =
  | 'pending'
  | 'processing'
  | 'ready'
  | 'stale'
  | 'failed'

export interface DocumentSuggestions {
  title?: string

  short_summary?: string
  detailed_summary?: string

  analysis_status?: AIAnalysisStatus
  generated_at?: string | null
  is_cached?: boolean
  message?: string

  tags?: number[]
  suggested_tags?: string[]

  correspondents?: number[]
  suggested_correspondents?: string[]

  document_types?: number[]
  suggested_document_types?: string[]

  storage_paths?: number[]
  suggested_storage_paths?: string[]

  dates?: string[] // ISO-formatted date string e.g. 2022-11-03
}

export interface DocumentAiSummary {
  analysis_status: AIAnalysisStatus
  short_summary?: string
  detailed_summary?: string
  generated_at?: string | null
  stale: boolean
}
