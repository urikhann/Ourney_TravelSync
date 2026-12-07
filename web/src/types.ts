// Shapes returned by the backend (see http://localhost:8000/docs)
export type User = { id: string; email: string; name: string; email_verified: boolean };
export type TokenOut = { access_token: string; user: User };

export type TripSummary = { id: string; name: string; city: string; start_date: string; end_date: string; member_count: number };
export type Member = { user_id: string; name: string; role: string; is_me: boolean; preferences_done: boolean; free_dates: string[] };
export type Trip = TripSummary & {
  invite_code: string; invite_url: string; members: Member[];
  invite?: { status: "active" | "expired" | "revoked"; expires_at: string };  // issue #18
  is_owner?: boolean;
  setup: { members: number; preferences_done: number; waiting_for: string[] };
};

// Ten taste features in the shared vector order.
// The same order is used by the survey, the database, the contracts and the recommender.
export const CATEGORIES = ["food", "cafe", "nature", "history", "art", "shopping", "activity", "entertainment", "relax", "festival"] as const;
export type Category = (typeof CATEGORIES)[number]; // = "food" | "cafe" | ... | "festival"

export type Preferences = {
  ratings: Record<Category, number>; // every feature → whole number 1..5 (raw score; the recommender makes weights)
  version: number;                   // 0 = never saved; every save adds 1
  submitted?: boolean;
  source?: "saved" | "custom" | "none";   // issue #21: same as my saved preferences, customized for this trip, or not answered
  saved_version?: number;                  // 0 = I have no saved preferences yet
};
// My saved preferences, reused for every trip (GET/PUT /me/preferences, issue #21)
export type SavedPreferences = { ratings: Record<Category, number>; version: number; saved: boolean; history: { version: number; saved_at: string }[] };

export type Exclusions = { tags: string[]; poi_ids: string[] }; // personal "never take me there" rules

export type FieldStatus = Record<string, string>; // e.g. { hours: "UNKNOWN", cost: "UNKNOWN", duration: "ESTIMATED" }
export type Place = {
  id: string; name: string; area: string; kind: string; category: string; features: Category[];
  indoor: boolean | null; avg_cost_krw: number | null; duration_min: number | null;
  image_url: string | null; place_url: string | null; lat: number; lng: number; field_status: FieldStatus;
  enriched_metadata?: EnrichedMeta;  // extra info from the data pipeline; missing values are null
  visitor_copy?: PoiVisitorCopy;
};
/** Enriched place info (travelsync_poi_metadata_enriched_v3.csv). Every value can be null = unknown. */
export type EnrichedMeta = Partial<Record<string, string | null>>;
export type Reason = { code: string; text: string; user_id?: string };
export type GroupPick = {
  poi_id: string; group_rank: number; mean_score: number; selection_gain: number | null; group_utility: number;
  member_scores: Record<string, number>; picked_for: string | null; reasons: Reason[]; place: Place | null;
  fit: number | null; member_fit: Record<string, number | null>;  // null for uncalibrated hybrid relevance
};
export type Removed = { poi_id: string; stage: string; rule: "member_exclusion" | "misery" | "no_features" | "lodging"; detail: string; place: Place | null };
export type Method = "gfar" | "average" | "awm";
export type Recommendations = {
  run_id: number; created_at: string; model_version: string; method: Method; awm_threshold: number | null;
  dataset_version: string; feature_schema_version: string; score_scale: "1-5" | "0-1" | "relative_relevance_0_1"; members: Record<string, string>;
  group: GroupPick[]; removed: Removed[];
  metrics: { eligible?: number; candidate_pool?: number; returned?: number; per_member_relevance?: Record<string, number>; min_member_relevance?: number };
};
export type RecommendationSelection = { runId: number; places: { id: string; name: string; visitor_copy?: PoiVisitorCopy }[] };

export type PlanItem = {
  arrival_min?: number; start_min?: number;
  breakfast_status?: "verified" | "inferred" | null;
  duration_source?: string; duration_estimated?: boolean;
  visit_category?: "cafe" | "meal" | "activity" | "evening";
  activity_category?: string;
  poi_id: string; start: string; end: string; locked: boolean; moved_from: string | null;
  lock_reason?: string | null; completed?: boolean;
  availability: { available: boolean | null; close?: string | null } | null; // null when the checker is off; available null = hours unknown
  place: Place | null; mean_score: number | null;
  arrival: string; travel_minutes: number; stay_minutes: number; visit_cost: number;
};
export type PlanningPoint = { label: string; latitude: number; longitude: number };
export type DailyComposition = {
  evening_enabled?: boolean;
  breakfast_enabled?: boolean;
  breakfast_require_verified?: boolean;
  meal_overlap_min?: number; meal_timezone?: "Asia/Seoul"; meal_policy_version?: "meal-1.0";
  meal_overrides?: { date: string; name: "breakfast" | "lunch" | "dinner";
    window?: { start_min: number; end_min: number } | null;
    preferred_start_min?: number | null; fixed_start_min?: number | null; required?: boolean }[];
  max_cafes: number; min_meals: number; max_meals: number; min_activities: number;
  min_activity_categories: number; separate_food_drink: boolean;
  meal_windows: { name: "breakfast" | "lunch" | "dinner"; start_min: number; end_min: number }[];
};
export type OptimizationInput = {
  gap_policy?: { enabled?: boolean; buffer_minutes?: number; rest_minutes?: number; reoptimize_minutes?: number; nearby_leg_minutes?: number };
  duration_overrides?: Record<string, number>;
  daily_composition?: DailyComposition;
  days: { date: string; start_min: number; end_min: number; start_point: PlanningPoint; end_point: PlanningPoint; breaks?: { start_min: number; end_min: number }[] }[];
  transport_mode: "walk" | "drive" | "transit";
  max_leg_minutes?: number | null; max_total_walk_minutes?: number | null;
  required_access?: string[]; excluded_poi_ids?: string[];
  locked_items?: { poi_id: string; date: string; start_min?: number | null }[];
};
export type Plan = {
  id: number; letter: string; variant: string; name: string; votes: number; stale: boolean; lock_revision: number;
  stats: { total_cost: number; cost_unknown_count?: number;
    daily_composition?: DailyComposition | null;
    routing_warnings?: string[];
    opening_hours_enforced?: boolean; walking_km_per_day: number | null;
    solver_status: string; validation_status: string; optimization_run_id: number; dataset_version: string; routing_version: string };
  days: { date: string; map_endpoints?: { start: PlanningPoint | null; end: PlanningPoint | null };
    gaps?: { before_poi_id: string; start_min: number; end_min: number; duration_minutes: number; reason: string }[]; breakfast_omitted?: boolean; evening_omitted?: boolean; items: PlanItem[]; start: string; start_label: string; end_label: string;
    end_arrival: string; return_travel_minutes: number }[];
};
export type PlansView = {
  plans: Plan[]; my_vote: number | null; voted: number; members: number; chosen_id: number | null;
  holidays: { date: string; name: string }[];
  availability_checked: boolean;
  setup: { default_composition: DailyComposition; dates: string[]; is_owner: boolean; recommendations_ready: boolean; planning_data_configured: boolean; points: Place[]; configuration?: OptimizationInput | null;
    recommendation_run_id?: number | null;
    recommendation_plan: { base_plan_id: number | null; configuration: OptimizationInput | null } };
  latest_optimization: { id: number; status: string; error_code: string | null; solver_status: string;
    validation_status: string; configuration: OptimizationInput | null;
    candidate_selection?: { catalogue_count: number; eligible_catalogue_count: number; selected_count: number;
      day_candidate_ids: Record<string, string[]> } | null;
    eligibility: { poi_id: string; schedule_eligible: boolean; reasons: string[] }[] } | null;
};
export type Features = { availability: boolean };
type PoiProviderSource = { provider: string; source_id: string; source_url: string; source_date: string; source_field: string };
export type PoiText = { source: string; source_lang: "ko" | "en" | "und"; source_revision?: string;
  source_url?: string; ko?: string | null; en?: string | null; parts?: Omit<PoiText, "parts">[];
  english_source?: PoiProviderSource; catalogue_en?: string };
export type PoiVisitorCopy = {
  fields: Partial<Record<string, PoiText>>;
  hours_notes?: Partial<Record<string, PoiText[]>>;
  schedule_reports?: { source: string | null; source_url: string | null; observed_at: string | null;
    hours: PoiText | null; closure: PoiText | null }[];
  official_reports?: (PoiProviderSource & { field: string; copy: PoiText })[];
};
export type PoiDetail = Place & {
  name_ko: string | null; address: string; phone: string | null; tags: string[]; feature_rules: string; source: string;
  dataset_version: string; closed_on_public_holidays?: boolean;
  hours: { day: string; open: string | null; close: string | null; status?: "UNKNOWN" }[];
};
export type Availability = { poi_id: string; available: boolean | null; reason: string | null; open: string | null; close: string | null; next_available: string | null };

// Onboarding survey ("travel tastes"), see GET /meta/tastes and GET/PUT /me/tastes
export type TasteOption = { code: string; label_ko: string; label_en: string; keywords: string[]; exclusion: string | null };
export type TasteQuestion = { code: string; label_ko: string; label_en: string; options: TasteOption[] };
export type TastesMeta = { version: string; max_picks: number; questions: TasteQuestion[] };
export type Tastes = {
  status: "done" | "skipped" | null; version: string; answers: Record<string, string[]>;
  keywords: string[]; avoid_keywords: string[]; exclusion_tags: string[];
};

// Trip chat (GET/POST /trips/{id}/chat). Agent replies follow contracts/agent.response.json.
export type AgentState = "PENDING" | "RUNNING" | "SUCCEEDED" | "NEEDS_CLARIFICATION" | "FAILED" | "CANCELLED";
export type AgentProposal = { date: string; remove_item_ids: string[]; add: { poi_id: string; start: string; date?: string }[] };
type SavedPlanProposal = { kind: "switch"; itinerary_id: number; label: string } | { kind: "regenerate" };
// Group approval of a suggestion (issue #19). A majority of members decides.
export type ProposalStatus = "PENDING" | "APPLYING" | "APPLIED" | "REJECTED" | "FAILED" | "STALE";
export type ProposalVotes = { approve: number; reject: number; needed: number; members: number; mine: boolean | null };
export type ProposalStopDetail = {
  poi_id: string; date: string; start_min: number; end_min: number; duration_minutes: number; duration_status: string;
  place: { id: string; name: string; category: string | null; description: string | null;
    visitor_copy?: PoiVisitorCopy;
    description_source_url: string | null; image_url: string | null; address: string | null;
    latitude: number | null; longitude: number | null; features: Category[]; map_url: string | null; metadata_available: boolean };
  hours: { status: string; windows: { start_min: number; end_min: number }[]; fits_visit: boolean | null; closed: boolean | null; checked_at: string | null };
  cost_per_person: { value: number | null; status: string; source: string | null; checked_at: string | null };
  recommendation_score: { value: number; semantics: "normalized_preference" | "relative_relevance" | "unspecified"; rank: number } | null;
  recommendation_reasons: { code: string; text: string }[];
};
export type ProposalMeasures = { travel_minutes: number; itinerary_minutes: number; visit_minutes: number; waiting_minutes: number; stops: number };
export type ProposalDetails = {
  schema_version: "proposal-details-1.0"; dataset_version: string; snapshot_created_at: string | null;
  original: ProposalStopDetail[]; proposed: ProposalStopDetail[];
  adjusted: { poi_id: string; name: string; date: string; before_start_min: number; after_start_min: number; before_end_min: number; after_end_min: number; stop: ProposalStopDetail }[];
  impact: { before: ProposalMeasures; after: ProposalMeasures; change: ProposalMeasures;
    days: { date: string; before: ProposalMeasures; after: ProposalMeasures; change: ProposalMeasures }[] } | null;
};
export type AgentInfo = {
  reply_localized?: Partial<Record<"en" | "ko", string>>;
  date_selection?: { dates: string[]; authorized_user_id: string; status: string };
  proposal_details?: ProposalDetails | null;
  dataset_version?: string | null;
  state: AgentState; reply: string; tool_calls: { name: string; summary: string }[]; proposal: AgentProposal | SavedPlanProposal | null; error?: string;
  proposal_status?: ProposalStatus; votes?: ProposalVotes;
  validation_status?: string; repair_strategy?: string;
  action_type?: string; affected_dates?: string[];
  pending_action?: { id: string; status: string; question_message_id: number | null; authorized_user_id: string; expires_at: string };
  affected_activities?: { date: string; poi_id: string; start_min: number; departure_min: number }[];
  removed?: { poi_id: string; start: string; name: string }[];
  result?: { status: ProposalStatus; reason?: string; start?: string | null; mode?: "keep" | "rebuild"; plan_run_id?: number;
    approve?: number; members?: number; date?: string; added?: string[] };
  event?: string;
};
export type ChatMessage = {
  id: number; kind: "user" | "agent"; text: string; reply_to: number | null; created_at: string;
  author: { id: string | null; name: string } | null;
  agent: AgentInfo | null;
};
export type ChatPage = { agent_name: string; messages: ChatMessage[] };

// Start / end location search on the Plan screen (GET /trips/{id}/locations?q=)
export type LocationHit = { id: string; name: string; sub: string; lat: number; lng: number; source: "popular" | "kakao" | "place" | "mine" | "recent" };
