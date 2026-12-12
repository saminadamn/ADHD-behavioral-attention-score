export type AttentionLabel = "Focused" | "Distracted" | "Impulsive";

export interface FeatureScores {
  response_length:   number;
  sentiment:         number;
  topic_shift_score: number;
  engagement_score:  number;
  latency_score:     number;
}

export interface AnalyzeRequest {
  teacher_prompt:            string;
  student_response:          string;
  response_latency:          number;
  previous_attention_state?: AttentionLabel | null;
  current_bas:               number;
  bas_history:               number[];
}

export interface AnalyzeResponse {
  features:                  FeatureScores;
  attention_state:           AttentionLabel;
  confidence:                number;
  reward:                    number;
  current_bas:               number;
  bas_history:               number[];
  previous_attention_state:  AttentionLabel | null;
  intervention:              string;
  rationale:                 string;
  tier:                      string;
}

export interface DatasetRecord {
  id:                number;
  teacher_prompt:    string;
  student_response:  string;
  response_latency:  number;
  attention_label:   AttentionLabel;
}

export interface DatasetStats {
  total:         number;
  focused:       number;
  distracted:    number;
  impulsive:     number;
  avg_latency:   number;
  avg_resp_len:  number;
}

export interface DatasetResponse {
  records: DatasetRecord[];
  stats:   DatasetStats;
  total:   number;
  offset:  number;
  limit:   number;
}

export interface SimulateResponse {
  phenotype:    string;
  sequence:     AttentionLabel[];
  bas_history:  number[];
  rewards:      number[];
  final_bas:    number;
  mean_bas:     number;
  min_bas:      number;
  max_bas:      number;
  iiv:          number;
  n_focused:    number;
  n_distracted: number;
  n_impulsive:  number;
}

export interface InterventionResponse {
  intervention: string;
  rationale:    string;
  tier:         string;
  label:        string;
}

export interface ResultsData {
  accuracy:     number;
  precision:    number;
  recall:       number;
  f1:           number;
  dataset_size: number;
  per_class: Record<string, { precision: number; recall: number; f1: number }>;
  confusion_matrix: number[][];
  label_names: string[];
}

export type SupportTier = "SUSTAIN" | "ENCOURAGE" | "SIMPLIFY" | "BREAK" | "PENDING";

export interface StudentView {
  id:                string;
  name:              string;
  current_bas:       number;
  tier:              SupportTier;
  last_state:        AttentionLabel | null;
  last_confidence:   number;
  last_intervention: string;
  last_rationale:    string;
  bas_history:       number[];
  turns:             number;
  n_focused:         number;
  n_distracted:      number;
  n_impulsive:       number;
  iiv:               number;
  simulated:         boolean;
}

export interface ClassroomView {
  class_id:            string;
  name:                string;
  created:             string;
  students:            StudentView[];
  n_students:          number;
  n_needing_attention: number;
  class_mean_bas:      number;
  any_simulated:       boolean;
}

export interface Band {
  key: string; label: string; detail: string; bloom: string; note: string;
}
export interface BandsResponse { bands: Band[]; note: string; }

export interface PracticeOption { kind: string; text: string; latency: number; }

export interface PracticeQuestion {
  band: string; band_label: string; band_detail: string;
  subject: string; bloom: string; prompt: string; options: PracticeOption[];
}

export interface FeatureBar {
  key: string; label: string; hint: string; value: number;
  threshold: number | null; rule: string | null; crossed: boolean;
}

export interface PracticeAnswer {
  attention_state: AttentionLabel; confidence: number; reward: number;
  tier: string; intervention: string; rationale: string;
  response_length: number; bars: FeatureBar[]; degraded: boolean;
}

export interface SweepStep {
  n_fillers: number; text: string; attention_state: AttentionLabel;
  confidence: number; engagement_score: number;
  completeness_score: number; repetition_score: number;
}
export interface SweepResponse { steps: SweepStep[]; degraded: boolean; caveat: string; }
