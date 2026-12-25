/**
 * TypeScript type definitions for the CNC Quote Platform API
 */

// Enums
export type ProcessingStatus = 'pending' | 'processing' | 'completed' | 'failed';
export type QuoteStatus = 'draft' | 'generated' | 'sent' | 'expired' | 'accepted' | 'declined';

export interface QuoteShareResponse {
  quote_id: string;
  share_token: string;
}

export interface PublicQuoteLineItem {
  part_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface PublicSellerInfo {
  company_name: string;
  company_address?: string | null;
  contact_name?: string | null;
  email?: string | null;
  phone?: string | null;
  brand_color?: string | null;
}

/** A manual line on a quote: extra charge, discount, or text-only note. */
export interface QuoteLineItem {
  kind: 'charge' | 'discount' | 'note';
  label: string;
  amount: number | string | null;
}

export interface PublicQuote {
  quote_number: string;
  title?: string | null;
  version?: number;
  adjustments?: QuoteLineItem[];
  attachments?: Array<{ id: string; original_filename: string; file_size: number }>;
  status: QuoteStatus;
  customer_name?: string | null;
  customer_company?: string | null;
  part_name?: string | null;
  material_name?: string | null;
  surface_finish_name?: string | null;
  inspection_level_name?: string | null;
  tolerance_notes?: string | null;
  line_items: PublicQuoteLineItem[];
  total_price: number;
  estimated_lead_time_days: number;
  valid_until: string;
  created_at: string;
  payment_terms?: string | null;
  delivery?: string | null;
  gst?: string | null;
  price_validity?: string | null;
  responded_at?: string | null;
  customer_response_note?: string | null;
  seller: PublicSellerInfo;
}

// Base types
export interface BoundingBox {
  x: number;
  y: number;
  z: number;
  volume: number;
}

export type DFMSeverity = 'error' | 'warning' | 'info';
export type ToleranceTier = 'general' | 'precision' | 'tight';

export interface QuantityBreak {
  quantity: number;
  unit_price: number;
  total_price: number;
  lead_time_days: number;
  is_selected: boolean;
  savings_pct_vs_single: number;
}

export interface DFMIssueCostImpact {
  code: string;
  title: string;
  severity: DFMSeverity;
  reason: string;
  estimated_cost_per_part: number;
}

export interface DFMIssue {
  severity: DFMSeverity;
  code: string;
  title: string;
  description: string;
  recommendation: string;
  penalty: number;
  confidence: number;
}

export interface DFMAnalysisResult {
  score: number;
  label: 'Excellent' | 'Good' | 'Moderate' | 'High Risk';
  issues: DFMIssue[];
  has_blocking_issue: boolean;
  total_penalty: number;
  confidence_score: number;
}

// Material
export interface Material {
  id: string;
  name: string;
  common_names: string | null;
  description: string | null;
  category: string;
  density: number;
  cost_per_kg: number;
  scrap_cost_per_kg: number;
  machining_difficulty_factor: number;
  availability_factor: number;
  is_active: boolean;
  /** null = shared system default; set = this workspace's own row. */
  user_id: string | null;
  /** The system default this row overrides, when it is a customisation. */
  source_id: string | null;
  created_at: string;
  updated_at: string;
}

// Surface Finish
export interface SurfaceFinish {
  id: string;
  name: string;
  description: string | null;
  cost_multiplier: number;
  fixed_cost: number;
  rate_per_kg: number;
  rate_per_sq_inch: number;
  rate_per_sq_ft: number;
  rate_per_piece: number;
  lead_time_addition_days: number;
  compatible_materials: string[] | null;
  is_active: boolean;
  /** null = shared system default; set = this workspace's own row. */
  user_id: string | null;
  /** The system default this row overrides, when it is a customisation. */
  source_id: string | null;
  created_at: string;
  updated_at: string;
}

// Inspection Level
export interface InspectionLevel {
  id: string;
  name: string;
  description: string | null;
  fixed_cost: number;
  percentage_cost: number;
  lead_time_addition_days: number;
  includes_certificate: boolean;
  includes_cmm_report: boolean;
  is_active: boolean;
  /** null = shared system default; set = this workspace's own row. */
  user_id: string | null;
  /** The system default this row overrides, when it is a customisation. */
  source_id: string | null;
  created_at: string;
  updated_at: string;
}

// CAD File
export interface CADFile {
  id: string;
  original_filename: string;
  file_format: string;
  file_size: number;
  file_hash: string;
  processing_status: ProcessingStatus;
  processing_error: string | null;
  created_at: string;
  processed_at: string | null;
}

export interface CADFileUploadResponse extends CADFile {
  message: string;
}

// Geometry Analysis
export interface GeometryAnalysis {
  id: string;
  cad_file_id: string;
  volume: number;
  surface_area: number;
  bounding_box: BoundingBox;
  min_wall_thickness: number | null;
  hole_count: number;
  hole_diameters_mm?: number[] | null;
  estimated_thread_count?: number;
  complexity_score: number;
  removal_ratio: number;
  triangle_count: number | null;
  vertex_count: number | null;
  analysis_time_seconds: number | null;
  dfm_analysis?: DFMAnalysisResult | null;
  created_at: string;
}

// Pricing
export interface PriceBreakdown {
  material_cost: number;
  machining_cost: number;
  finish_cost: number;
  inspection_cost: number;
  subtotal: number;
  margin_factor: number;
  total_price: number;
  unit_price: number;
}

export interface PricingOverrides {
  material_cost_per_kg?: number;
  material_density?: number;
  material_machining_difficulty_factor?: number;
  scrap_cost_per_kg?: number;
  include_scrap_saving?: boolean;
  surface_finish_fixed_cost?: number;
  surface_finish_cost_multiplier?: number;
  surface_finish_rate_per_kg?: number;
  surface_finish_rate_per_sq_inch?: number;
  surface_finish_rate_per_sq_ft?: number;
  surface_finish_rate_per_piece?: number;
  inspection_fixed_cost?: number;
  inspection_percentage_cost?: number;
  machine_hourly_rate?: number;
  machine_setup_hourly_rate?: number;
  machine_efficiency_rate?: number;
  machine_setup_time_hours?: number;
  machine_name?: string;
  /** Catalog machine row to price with. */
  machine_rate_id?: string;
  margin_factor?: number;
  vendor_margin_pct?: number;
  platform_commission_pct?: number;
  tolerance_tier?: ToleranceTier;
  lead_time_days?: number;
  /** Tools picked from the tool library: "end mill:12" -> tool_id. */
  tool_selections?: Record<string, string>;
}

export interface LibraryTool {
  tool_id: string;
  supplier: string;
  series: string;
  kind: string;
  diameter_mm: number;
  dia_min_mm: number | null;
  dia_max_mm: number | null;
  coating: string;
  iso_groups: string[];
  price_inr: number;
  pack_qty: number;
  life_min: number;
  total_life_min?: number;
  regrinds: number;
  cost_per_min: number;
  status: string;
  price_is_from_price: boolean;
}

export interface ToolLibraryResponse {
  kind: string;
  diameter_mm: number;
  material: string;
  found: boolean;
  count: number;
  tools: LibraryTool[];
  message?: string;
  nearest?: { tool_id: string; supplier: string; diameter_mm: number }[];
}

export interface ToolCoverageResponse {
  tools_in_library: number;
  gap_count: number;
  gaps: { kind: string; material: string; diameter_mm: number | null }[];
}

export interface ProcessRoutingOperation {
  operation: string;
  process: string;
  machine_type: string;
  setup_time_minutes: number;
  cycle_time_minutes: number;
  remarks?: string;
}

export interface VendorMatchSummary {
  vendor_id: string;
  vendor_name: string;
  score: number;
  details: Record<string, unknown>;
}

export interface PricingRequest {
  cad_file_id: string;
  material_id: string;
  surface_finish_id: string;
  inspection_level_id: string;
  quantity: number;
  pricing_overrides?: PricingOverrides;
}

export interface BatchPricingRequest {
  cad_file_ids: string[];
  material_id: string;
  surface_finish_id: string;
  inspection_level_id: string;
  quantity: number;
  pricing_overrides?: PricingOverrides;
}

export interface PricingResponse {
  cad_file_id: string;
  file_name: string;
  quantity: number;
  material: Material;
  surface_finish: SurfaceFinish;
  inspection_level: InspectionLevel;
  volume_cm3: number;
  weight_kg: number;
  bounding_box: BoundingBox;
  complexity_score: number;
  dfm_analysis?: DFMAnalysisResult | null;
  price_breakdown: PriceBreakdown;
  estimated_lead_time_days: number;
  pricing_explanation: Record<string, unknown>;
}

export interface BatchPricingResponse {
  results: PricingResponse[];
  priced_count: number;
}

// Quote
export interface QuoteCreateRequest {
  previous_version_id?: string;
  line_items?: QuoteLineItem[];
  cad_file_id: string;
  material_id: string;
  surface_finish_id: string;
  inspection_level_id: string;
  quantity: number;
  customer_id?: string;
  pricing_overrides?: PricingOverrides;
  customer_name?: string;
  customer_email?: string;
  customer_company?: string;
  rfq_number?: string;
  part_name?: string;
  part_number?: string;
  revision?: string;
  rfq_date?: string;
  quote_due_date?: string;
  annual_volume?: number;
  batch_size?: number;
  target_price?: number;
  application?: string;
  raw_form?: string;
  raw_size?: string;
  net_weight_kg?: number;
  raw_weight_kg?: number;
  buy_to_fly_ratio?: number;
  requested_surface_finish?: string;
  tolerance_notes?: string;
  hsn_code?: string;
  complexity_level?: string;
  process_routing?: ProcessRoutingOperation[];
  required_certifications?: string[];
  price_validity?: string;
  gst?: string;
  delivery?: string;
  payment_terms?: string;
  incoterms?: string;
  tooling_ownership?: string;
  packaging?: string;
  terms_and_conditions?: string;
  dfm_exceptions?: string;
  notes?: string;
}

export interface BatchQuoteCreateRequest {
  cad_file_ids: string[];
  material_id: string;
  surface_finish_id: string;
  inspection_level_id: string;
  quantity: number;
  pricing_overrides?: PricingOverrides;
  customer_name?: string;
  customer_email?: string;
  customer_company?: string;
  rfq_number?: string;
  part_name?: string;
  part_number?: string;
  revision?: string;
  rfq_date?: string;
  quote_due_date?: string;
  annual_volume?: number;
  batch_size?: number;
  target_price?: number;
  application?: string;
  raw_form?: string;
  raw_size?: string;
  net_weight_kg?: number;
  raw_weight_kg?: number;
  buy_to_fly_ratio?: number;
  requested_surface_finish?: string;
  tolerance_notes?: string;
  hsn_code?: string;
  complexity_level?: string;
  process_routing?: ProcessRoutingOperation[];
  required_certifications?: string[];
  price_validity?: string;
  gst?: string;
  delivery?: string;
  payment_terms?: string;
  incoterms?: string;
  tooling_ownership?: string;
  packaging?: string;
  terms_and_conditions?: string;
  dfm_exceptions?: string;
  notes?: string;
}

export interface CombinedQuoteLineItemRequest {
  cad_file_id: string;
  material_id: string;
  surface_finish_id: string;
  inspection_level_id: string;
  quantity: number;
}

export interface CombinedQuoteCreateRequest {
  previous_version_id?: string;
  line_items?: QuoteLineItem[];
  items: CombinedQuoteLineItemRequest[];
  pricing_overrides?: PricingOverrides;
  customer_id?: string;
  customer_name?: string;
  customer_email?: string;
  customer_company?: string;
  rfq_number?: string;
  part_name?: string;
  part_number?: string;
  revision?: string;
  rfq_date?: string;
  quote_due_date?: string;
  annual_volume?: number;
  batch_size?: number;
  target_price?: number;
  application?: string;
  raw_form?: string;
  raw_size?: string;
  net_weight_kg?: number;
  raw_weight_kg?: number;
  buy_to_fly_ratio?: number;
  requested_surface_finish?: string;
  tolerance_notes?: string;
  hsn_code?: string;
  complexity_level?: string;
  process_routing?: ProcessRoutingOperation[];
  required_certifications?: string[];
  price_validity?: string;
  gst?: string;
  delivery?: string;
  payment_terms?: string;
  incoterms?: string;
  tooling_ownership?: string;
  packaging?: string;
  terms_and_conditions?: string;
  dfm_exceptions?: string;
  notes?: string;
}

export interface BatchQuoteResponse {
  quotes: Quote[];
  total_price: number;
  quote_count: number;
}

export interface PointsPackage {
  id: string;
  name: string;
  points: number;
  price_minor: number;
  currency: string;
  is_active: boolean;
  display_order: number;
}

export interface CreatePointsPackageRequest {
  package_code: string;
  name: string;
  points: number;
  price_minor: number;
  currency: string;
  is_active: boolean;
  display_order: number;
}

export interface UpdatePointsPackageRequest {
  name?: string;
  points?: number;
  price_minor?: number;
  currency?: string;
  is_active?: boolean;
  display_order?: number;
}

export interface PointsWallet {
  balance_points: number;
}

export interface PointsLedgerEntry {
  id: string;
  delta_points: number;
  balance_after: number;
  action: string;
  description: string | null;
  created_at: string;
}

export interface CreateCheckoutSessionRequest {
  package_id: string;
  success_url?: string;
  cancel_url?: string;
}

export interface CreateCheckoutSessionResponse {
  checkout_url: string;
  session_id: string;
}

export interface Quote {
  id: string;
  quote_number: string;
  /** User-given name shared by every version; the number stays the reference. */
  title?: string | null;
  version: number;
  root_quote_id: string | null;
  superseded_at: string | null;
  customer_viewed_at: string | null;
  line_items: QuoteLineItem[] | null;
  engine_total: number | string | null;
  customer_name: string | null;
  customer_email: string | null;
  customer_company: string | null;
  rfq_number?: string | null;
  part_name?: string | null;
  part_number?: string | null;
  revision?: string | null;
  rfq_date?: string | null;
  quote_due_date?: string | null;
  annual_volume?: number | null;
  batch_size?: number | null;
  target_price?: number | null;
  application?: string | null;
  raw_form?: string | null;
  raw_size?: string | null;
  net_weight_kg?: number | null;
  raw_weight_kg?: number | null;
  buy_to_fly_ratio?: number | null;
  requested_surface_finish?: string | null;
  tolerance_notes?: string | null;
  hsn_code?: string | null;
  complexity_level?: string | null;
  process_routing?: ProcessRoutingOperation[] | null;
  matched_vendor?: VendorMatchSummary | null;
  vendor_match_details?: Record<string, unknown> | null;
  cad_file: CADFile;
  material: Material;
  surface_finish: SurfaceFinish;
  inspection_level: InspectionLevel;
  quantity: number;
  material_cost: number;
  machining_cost: number;
  finish_cost: number;
  inspection_cost: number;
  subtotal: number;
  margin_factor: number;
  total_price: number;
  unit_price: number;
  estimated_lead_time_days: number;
  status: QuoteStatus;
  valid_until: string;
  customer_id?: string | null;
  share_token?: string | null;
  responded_at?: string | null;
  customer_response_note?: string | null;
  predicted_costing?: Record<string, unknown> | null;
  actual_costing?: Record<string, unknown> | null;
  pdf_path: string | null;
  price_validity?: string | null;
  gst?: string | null;
  delivery?: string | null;
  payment_terms?: string | null;
  incoterms?: string | null;
  tooling_ownership?: string | null;
  packaging?: string | null;
  terms_and_conditions?: string | null;
  dfm_exceptions?: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface QuoteListItem {
  id: string;
  quote_number: string;
  title?: string | null;
  version?: number;
  cad_file_id: string | null;
  customer_name: string | null;
  total_price: number;
  status: QuoteStatus;
  valid_until: string;
  created_at: string;
  responded_at: string | null;
  customer_response_note: string | null;
}

// App State
export interface QuoteConfiguration {
  cadFile: CADFile | null;
  geometry: GeometryAnalysis | null;
  materialId: string | null;
  surfaceFinishId: string | null;
  inspectionLevelId: string | null;
  quantity: number;
  customerName: string;
  customerEmail: string;
  customerCompany: string;
  notes: string;
}

// Authentication
export interface UserProfile {
  id: string;
  full_name: string;
  email: string;
  company_name: string;
  company_address: string;
  phone_number: string | null;
  company_logo_url: string | null;
  brand_color: string | null;
  gstin: string | null;
  plan: 'free' | 'pro';
  plan_expires_at: string | null;
  // Drives admin-only navigation. The server re-checks authorization on every
  // privileged request, so this is a UI hint, never the control itself.
  role: 'user' | 'admin';
  /** Confirmed ownership of the signup address. Gates the admin role. */
  email_verified: boolean;
  /** TOTP second factor is active on this account. */
  totp_enabled: boolean;
  created_at: string;
}

export interface UpdateProfileRequest {
  full_name: string;
  company_name: string;
  company_address: string;
  phone_number?: string;
  gstin?: string;
  brand_color?: string;
  logo?: File;
}

export interface LoginRequest {
  email: string;
  password: string;
  /** Six-digit authenticator code or a recovery code, when 2FA is on. */
  totp_code?: string;
}

export interface SignupRequest {
  full_name: string;
  email: string;
  password: string;
  company_name: string;
  company_address?: string;
  logo?: File;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user: UserProfile;
}


// ============================================================================
// Customers (CRM-lite)
// ============================================================================

export interface Customer {
  id: string;
  name: string;
  email?: string | null;
  company?: string | null;
  phone?: string | null;
  gstin?: string | null;
  notes?: string | null;
  created_at: string;
  updated_at: string;
  quote_count: number;
  total_quoted_value: number;
  accepted_count: number;
  declined_count: number;
  last_quote_at?: string | null;
}

export interface CustomerCreateRequest {
  name: string;
  email?: string;
  company?: string;
  phone?: string;
  gstin?: string;
  notes?: string;
}

export type CustomerUpdateRequest = Partial<CustomerCreateRequest>;

// ============================================================================
// Admin
// ============================================================================

export interface AdminOverview {
  days: number;
  users_total: number;
  users_new: number;
  users_active: number;
  users_pro: number;
  users_suspended: number;
  quotes_total: number;
  quotes_new: number;
  quotes_accepted: number;
  cad_failed: number;
  daily: Array<{ date: string; signups: number; quotes: number }>;
}

export interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  company_name: string;
  plan: 'free' | 'pro' | string;
  plan_expires_at: string | null;
  plan_active: boolean;
  is_admin: boolean;
  is_active: boolean;
  email_verified: boolean;
  totp_enabled: boolean;
  quote_count: number;
  created_at: string | null;
  last_login_at: string | null;
  last_activity_at: string | null;
}

export interface AdminPage<T> {
  items: T[];
  total: number;
}

export interface AdminCadFailure {
  id: string;
  original_filename: string;
  file_format: string;
  file_size: number;
  processing_status: string;
  processing_error: string | null;
  created_at: string | null;
  user_id: string;
  user_email: string;
}

export interface AdminSecurityEvent {
  id: string;
  created_at: string;
  event: string;
  outcome: 'success' | 'failure' | 'denied' | string;
  user_id: string | null;
  email: string | null;
  ip: string | null;
  path: string | null;
  details: Record<string, unknown> | null;
}

export interface AdminPrivacySummary {
  user: AdminUser;
  counts: Record<string, number>;
  consents: Array<{
    created_at: string | null;
    policy_version: string;
    necessary: boolean;
    preferences: boolean;
    analytics: boolean;
    marketing: boolean;
    source: string;
  }>;
}

export interface QuoteVersion {
  id: string;
  quote_number: string;
  version: number;
  status: QuoteStatus;
  total_price: number | string;
  created_at: string;
  superseded_at: string | null;
  customer_viewed_at: string | null;
  responded_at: string | null;
}

export interface QuoteTemplate {
  id: string;
  name: string;
  payload: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface QuoteAttachment {
  id: string;
  original_filename: string;
  content_type: string;
  file_size: number;
  share_with_customer: boolean;
  created_at: string | null;
}

export interface ToolStockItem {
  tool_id: string;
  supplier: string;
  in_library: boolean;
  units_on_hand: number;
  used_min: number;
  series?: string;
  kind?: string;
  diameter_mm?: number;
  life_min?: number;
  regrinds?: number;
  total_life_min?: number;
  remaining_min?: number;
  pending_this_grind_min?: number;
  regrinds_done?: number;
  units_to_buy?: number;
  state?: 'ok' | 'low' | 'out';
  counted_from?: string;
}
