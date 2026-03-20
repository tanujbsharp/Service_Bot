export interface ChatMessage {
  id: string;
  role: 'user' | 'bot';
  content: string;
  images?: string[];
  timestamp: Date;
  troubleshoot_tree?: TreeNode | null;
  response_tree?: ResponseStep[] | null;
  citations?: CitationItem[];
  section_images?: SectionImage[];
}

export interface TreeNode {
  id: string;
  title: string;
  description: string;
  check_type?: string;
  image_refs: string[];
  pass_next?: string | null;
  fail_next?: string | null;
  children: TreeNode[];
}

export interface ResponseStep {
  order: number;
  instruction: string;
  image_refs: string[];
  warning?: string;
  duration_minutes?: number;
}

export interface CitationItem {
  chunk_id: string;
  page: number;
  section: string;
  confidence: number;
}

export interface SectionImage {
  image_id: string;
  page: number;
  section: string;
  caption?: string;
}

export interface ChatSession {
  session_id: string;
  title: string;
  kb_id?: string;
  updated_at: Date;
  message_count: number;
}

export interface KBUploadResponse {
  kb_id: string;
  status: string;
}

export interface KBStatusResponse {
  status: string;
  progress_pct: number;
  stats?: {
    pages: number;
    chunks: number;
    images: number;
  };
}

export interface HealthResponse {
  status: string;
  version: string;
}
