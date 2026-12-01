export const FILE_TYPES = ["pdf", "docx", "xlsx", "pptx", "txt", "md"] as const;
export type FileType = (typeof FILE_TYPES)[number];
export const TEXT_STATUSES = ["PENDING", "EXTRACTED", "NO_TEXT", "FAILED"] as const;
export type TextStatus = (typeof TEXT_STATUSES)[number];

export interface KnowledgeDocument {
  id: string;
  project_id: string | null;
  project_name: string | null;
  meeting_id: string | null;
  meeting_title: string | null;
  title: string;
  original_filename: string;
  file_type: FileType;
  size_bytes: number;
  page_count: number | null;
  text_status: TextStatus;
  status_message: string | null;
  chunk_count: number;
  char_count: number;
  uploaded_by: string | null;
  uploaded_at: string;
  indexed_at: string | null;
  /** Role-based workspace PHASE 6: kind of knowledge and "verified knowledge" (PM / PL other than the uploader) */
  category?: KnowledgeCategory | null;
  verified_by?: string | null;
  verified_at?: string | null;
  can_verify?: boolean;
}

export type KnowledgeCategory = "DEV_GUIDE" | "API_SPEC" | "DESIGN" | "INCIDENT" | "OPERATION" | "OTHER";

export interface KnowledgeChunk {
  id: string;
  position: number;
  location: Record<string, unknown>;
  location_label: string;
  text: string;
}

export interface KnowledgeDocumentDetail extends KnowledgeDocument {
  chunks: KnowledgeChunk[];
}

export interface KnowledgeDocumentUpdate {
  title?: string;
  project_id?: string;
  meeting_id?: string | null;
  category?: KnowledgeCategory | null;
}

export type SearchKind = "MEETING" | "DOCUMENT";

export interface SearchRequest {
  project_id: string;
  query: string;
  kinds?: SearchKind[];
  date_from?: string;
  date_to?: string;
  document_ids?: string[];
  limit?: number;
  file_types?: FileType[]; // PI-6
}

export interface DocumentSearchHit {
  document_id: string;
  document_title: string;
  file_type: FileType;
  chunk_id: string;
  location: Record<string, unknown>;
  location_label: string;
  snippet: string;
  text: string;
  matched: string[];
  score: number;
  relative: number;
  match?: "LEXICAL" | "SEMANTIC"; // PI-6: SEMANTIC = similar meaning, no shared word needed
  similarity?: number | null;
}

export interface MeetingSearchHit {
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
  source_type: string;
  source_label: string;
  source_record_id: string;
  timestamp: string;
  snippet: string;
  matched: string[];
  score: number;
  relative: number;
  match?: "LEXICAL" | "SEMANTIC"; // PI-6: SEMANTIC = similar meaning, no shared word needed
  similarity?: number | null;
}

export interface SearchResponse {
  project_id: string;
  query_words: string[];
  documents: DocumentSearchHit[];
  meetings: MeetingSearchHit[];
  searched_documents: number;
  searched_meetings: number;
  note: string | null;
  semantic?: "OFF" | "ON" | "UNAVAILABLE";
}

export interface SemanticStatus {
  enabled: boolean;
  model: string;
  installed: boolean | null;
  covered: number | null;
  total: number | null;
  pending: boolean;
}
