export type OrgRole =
  | 'platform_super_admin'
  | 'org_owner'
  | 'org_admin'
  | 'safety_manager'
  | 'security_operator'
  | 'analyst'
  | 'viewer'
  | 'admin'
  | 'operator';

export interface User {
  id: string | number;
  email: string;
  name: string;
  full_name?: string;
  phone?: string;
  department?: string;
  organization?: string;
  organization_id?: string;
  location?: string;
  employee_id?: string;
  profile_picture?: string;
  is_verified?: boolean;
  role: OrgRole;
  is_platform_admin?: boolean;
  avatar_url?: string;
  is_active?: boolean;
  created_at?: string;
  last_login?: string;
}

export interface Organization {
  id: string;
  name: string;
  slug?: string;
  industry?: string;
  plan_tier: string;
  camera_quota: number;
  retention_days: number;
  status?: string;
  role?: OrgRole;
}

export interface Site {
  id: string;
  organization_id: string;
  name: string;
  address: string;
  timezone: string;
  created_at?: string;
}

export interface OrgMember {
  membership_id: number;
  user_id: number;
  email: string;
  name: string;
  role: OrgRole;
  status: string;
  created_at: string;
}

export interface ApiKeyRecord {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  last_used_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
}

export interface AuditLogEntry {
  id: number;
  actor_user_id: number;
  action: string;
  resource_type: string;
  resource_id: string;
  metadata?: Record<string, any>;
  ip_address?: string;
  created_at: string;
}

export interface Camera {
  id: string;
  name: string;
  location: string;
  stream_url: string;
  zone: string;
  status: 'online' | 'offline' | 'maintenance';
  sensitivity: number;
  confidence_threshold: number;
  owner_id: string;
  created_at: string;
  updated_at: string;
  last_frame_url?: string;
}

export type AlertSeverity = 'low' | 'medium' | 'high' | 'critical';
export type AlertStatus = 'active' | 'acknowledged' | 'resolved' | 'escalated' | 'false_positive';
export type AnalysisStatus = 'queued' | 'processing' | 'completed' | 'failed' | 'degraded' | 'skipped';
export type ReviewStatus = 'pending_review' | 'confirmed' | 'escalated' | 'false_positive';

export interface StructuredIncidentAnalysis {
  incident_summary: string;
  visible_observations: string[];
  uncertainty_notes: string[];
  potential_hazards: string[];
  recommended_actions: string[];
  severity_assessment: AlertSeverity;
  human_review_required: boolean;
  is_calibrated_probability: false;
  calibration_disclaimer?: string;
}

export interface IncidentIntelligenceRecord {
  id: number;
  event_id?: number | null;
  camera_id: string;
  event_type: string;
  status: AnalysisStatus;
  review_status: ReviewStatus;
  reviewed_by?: string | null;
  review_notes?: string | null;
  provider?: string | null;
  model?: string | null;
  fallback_used: boolean;
  latency_ms?: number | null;
  redacted_snapshot_path?: string | null;
  raw_snapshot_path?: string | null;
  redaction_applied: boolean;
  analysis?: StructuredIncidentAnalysis | null;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProviderHealthSummary {
  primary_provider: string;
  fallback_enabled: boolean;
  fallback_providers: string[];
  external_vlm_authorized: boolean;
  privacy_redaction_enabled: boolean;
  providers: Record<string, { configured: boolean; model: string; base_url?: string }>;
  queue?: {
    enqueued: number;
    processed: number;
    deduplicated: number;
    cooldown_skipped: number;
    dropped_full: number;
    queue_depth: number;
    max_queue_size: number;
    active_workers: number;
    running: boolean;
    celery_enabled: boolean;
  };
}

export interface CitationRef {
  ref_id: string;
  source_type: 'incident_rag' | 'event_db';
  record_id: string;
  snippet: string;
  location?: string | null;
  timestamp?: string | null;
}

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
  label: string;
  confidence: number;
}

export interface Alert {
  id: string;
  event_id?: number;
  camera_id: string;
  camera_name: string;
  anomaly_type: string;
  severity: AlertSeverity;
  confidence: number;
  frame_snapshot_url: string;
  video_clip_url?: string;
  bounding_boxes: BoundingBox[];
  status: AlertStatus;
  acknowledged_by?: string;
  resolved_at?: string;
  created_at: string;
  location: string;
  intelligence?: IncidentIntelligenceRecord | null;
}

export type ReportType = 'summary' | 'detailed' | 'executive';

export interface Report {
  id: string;
  title: string;
  type: ReportType;
  date_from: string;
  date_to: string;
  camera_ids: string[];
  content: ReportContent;
  pdf_url?: string;
  status: 'pending' | 'generating' | 'completed' | 'failed';
  created_by: string;
  created_at: string;
}

export interface ReportContent {
  summary?: string;
  total_alerts: number;
  alerts_by_severity: Record<AlertSeverity, number>;
  alerts_by_camera: { camera_id: string; count: number }[];
  timeline: { date: string; count: number }[];
}

export interface SystemMetrics {
  gpu_usage: number;
  cpu_usage: number;
  memory_usage: number;
  inference_latency: number;
  queue_depth: number;
  websocket_connections: number;
  uptime: number;
}

export interface ServiceStatus {
  name: string;
  status: 'online' | 'offline' | 'degraded';
  latency?: number;
  last_check: string;
}

export interface AppSettings {
  platform_name: string;
  timezone: string;
  date_format: string;
  theme: 'dark' | 'light';
  language: string;
  email_alerts: boolean;
  alert_email?: string;
  alert_severity_threshold: AlertSeverity;
  notification_sound: boolean;
  webhook_url?: string;
  inference_backend: 'pytorch' | 'onnx' | 'tensorrt';
  detection_confidence: number;
  nms_threshold: number;
  max_detections: number;
}

export interface KPIMetrics {
  active_cameras: number;
  total_cameras: number;
  alerts_today: number;
  alerts_delta: number;
  avg_inference_speed: number;
  anomalies_detected: number;
  severity_breakdown: Record<AlertSeverity, number>;
}

export interface AnalyticsData {
  overview: {
    total_alerts: number;
    total_cameras: number;
    avg_response_time: number;
    uptime_percentage: number;
  };
  timeline: { timestamp: string; count: number }[];
  by_camera: { camera_id: string; name: string; count: number }[];
  by_type: { type: string; count: number }[];
  by_severity: { severity: AlertSeverity; count: number }[];
  hourly_heatmap: { hour: number; count: number }[];
  confidence_distribution: { range: string; count: number }[];
}

export interface PaginatedResponse<T> {
  data: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export type CameraSourceType = 'rtsp' | 'onvif' | 'ip_camera' | 'nvr' | 'usb' | 'upload' | 'demo';

export interface BackendCamera {
  id: string;
  name: string;
  site_name: string;
  camera_group: string;
  zone: string;
  location: string;
  source_type: CameraSourceType;
  masked_stream_url: string;
  has_credentials: boolean;
  resolution: string;
  target_fps: number;
  status: 'online' | 'offline' | 'maintenance' | 'degraded';
  maintenance_mode: boolean;
  fps: number;
  latency_ms: number;
  uptime_pct: number;
  reconnect_count: number;
  last_error?: string | null;
  last_seen_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DetectionPluginInfo {
  plugin_id: string;
  display_name: string;
  category: 'industrial_safety' | 'security' | 'operational';
  availability: 'active' | 'experimental' | 'unavailable';
  availability_note: string;
}

export interface SafetyRule {
  id: string;
  camera_id: string;
  site_name: string;
  name: string;
  description: string;
  rule_type: string;
  plugin_id: string;
  geometry: {
    points?: [number, number][];
    line?: [number, number][];
    direction?: string;
    safety_distance_meters?: number;
  };
  classes: string[];
  min_duration_seconds: number;
  confidence_threshold: number;
  cooldown_seconds: number;
  schedule: {
    mode: 'always' | 'working_hours' | 'after_hours' | 'custom';
    start_hour?: number;
    end_hour?: number;
    days?: number[];
  };
  severity: AlertSeverity;
  recipients: string[];
  version: number;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}
