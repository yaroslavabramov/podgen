export interface Preset {
  long_episode_limits?: {
    min_minutes: number;
    max_research_jobs: number;
    writing_max_cost_usd: string;
  } | null;
  voice_provider?: string;
  default_cast?: ShowCast;
  id: string;
  name: string;
  hash: string;
  language: string;
  format: 'solo' | 'dialogue';
  hosts: { name: string; character: string; role: string; voice_id?: string }[];
}
export interface Session {
  csrf_token: string;
  actor_id: string;
  project_id: string;
  paid_actions: boolean;
  paid_previews?: boolean;
  presets: Preset[];
  deferred: { name: string; reason: string }[];
}
export interface ShowInput {
  cast?: ShowCast | null;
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
export interface WritingBudgetStop {
  stop_id: string;
  stage: string;
  recorded_microusd: number;
  limit_microusd: number;
  stage_limit_microusd: number;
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
  budget_stop?: WritingBudgetStop | null;
  shortfall?: { current_words: number; minimum_words: number; target_words: number } | null;
  verified_audio: boolean;
  active: boolean;
  needs_attention: boolean;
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
  max_research_jobs?: number;
  writing_max_cost_usd?: string;
  storyteller_id?: string;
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
  context_seconds?: number;
  script_spans?: { utterance_id: string; char_start: number; char_end: number }[];
  id: string;
  route: string;
  expected: string;
  recognized: string;
  start_seconds: number;
  end_seconds: number;
}
export interface Findings {
  repair_master_id?: string | null;
  repair_master_sha256?: string | null;
  can_repair_new_takes?: boolean;
  candidates: Finding[];
  can_repair: boolean;
  matches_current_master: boolean;
  repairs: {
    candidate_id: string;
    text: string;
    start_seconds?: number;
    end_seconds?: number;
    context_seconds?: number;
    script_spans?: Finding['script_spans'];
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

export interface CastHost {
  id: 'host-1' | 'host-2';
  name: string;
  voice_id: string;
  role: 'teller' | 'listener';
  manner: string;
  manner_preset: string | null;
}
export interface ShowCast {
  version: 'show-cast/1';
  hosts: CastHost[];
  relationship: string;
  relationship_preset: string | null;
}
export interface CastingSuggestions {
  version: string;
  manners: { id: string; name: string; description: string }[];
  relationships: { id: string; name: string; description: string }[];
}
export interface Voice {
  id: string;
  name: string;
  description: string;
  language: string | null;
  gender: string | null;
  has_sample: boolean;
  sample_url?: string | null;
}
export interface Audition {
  id: string;
  status: 'prepared' | 'queued' | 'running' | 'completed' | 'failed' | 'interrupted';
  phase?: 'writing' | 'recording' | null;
  settings_hash: string;
  settings: {
    kind?: 'voice';
    preset_id: string;
    preset_hash: string;
    cast?: ShowCast;
    audience?: string;
    voice_id?: string;
  };
  confirmation: string;
  max_cost_usd: string;
  created_at: string;
  updated_at: string;
  error_code: string | null;
  utterances: { speaker: string; text: string }[] | null;
  has_audio: boolean;
  cost: { audio_usd: string; text_usd: string | null; invoice_verified: boolean } | null;
}
