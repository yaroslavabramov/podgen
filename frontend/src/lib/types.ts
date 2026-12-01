export interface Preset {
  id: string;
  name: string;
  hash: string;
  language: string;
  format: 'solo' | 'dialogue';
  hosts: { name: string; character: string; role: string }[];
}
export interface Session {
  csrf_token: string;
  actor_id: string;
  project_id: string;
  paid_actions: boolean;
  presets: Preset[];
  deferred: { name: string; reason: string }[];
}
export interface ShowInput {
  name: string;
  description: string;
  audience: string;
  minutes: number;
  color: number;
  preset_id: string;
  preset_hash: string;
}
export interface Show extends ShowInput {
  id: string;
  revision: number;
}
export interface Episode {
  run_id: string;
  revision: number;
  status: string;
  phase: string;
  desired_state: string;
  topic: string;
  language: string;
  format: string;
  target_seconds: string;
  created_at: string;
  updated_at: string;
  error_code: string | null;
  verified_audio: boolean;
  worker_available?: boolean;
  active?: boolean;
  acceptance: { reason: string; accepted_at: string; audio_sha256: string } | null;
  show_id: string | null;
  show_revision: number | null;
  archived: boolean;
  command_id: string | null;
  operation: string | null;
  command_status: string | null;
  command_error: string | null;
}
export interface EpisodePage {
  items: Episode[];
  next_cursor: string | null;
}
export interface EpisodeInput {
  run_id: string;
  show_id: string;
  show_revision: number;
  topic: string;
  minutes: number;
  knowledge_cutoff: string;
}
export interface Utterance {
  utterance_id?: string;
  speaker: string;
  text: string;
}
export interface Editorial {
  plan: { candidate: Record<string, unknown>; review: Record<string, unknown> } | null;
  script: { utterances: Utterance[]; checked?: boolean } | null;
}
export interface Finding {
  id: string;
  route: string;
  expected: string;
  recognized: string;
  start_seconds: number;
  end_seconds: number;
}
export interface Findings {
  candidates: Finding[];
  can_repair: boolean;
  matches_current_master: boolean;
  repairs: {
    candidate_id: string;
    text: string;
    target_check: { heard_as_written: boolean } | null;
  }[];
}
export interface HistoryEvent {
  revision: number;
  created_at: string;
  milestone: string;
}
export interface Sources {
  sources: {
    title: string;
    url: string;
    domain: string;
    status: 'available' | 'partial' | 'unavailable' | 'not_acquired';
    coverage: string | null;
  }[];
}

export interface Media {
  audio_sha256: string;
  duration: number;
  peaks: number[];
  utterances: (Utterance & { start_seconds: number | null })[];
}

export interface StoryPlan {
  question: string;
  checked: boolean;
  acts: {
    title: string;
    description: string;
    duration: { min_seconds: number; max_seconds: number } | null;
  }[];
  ending: string | null;
  duration: { min_seconds: number; max_seconds: number } | null;
  hosts: string[];
}
