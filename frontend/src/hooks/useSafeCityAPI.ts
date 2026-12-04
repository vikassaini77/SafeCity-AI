import { useEffect, useRef } from 'react';
import { fetchWithAuth, getAccessToken, getActiveOrgId, resolveSignedMediaUrl } from '../lib/api';
import { useAppStore, useAuthStore } from '../store/authStore';
import { Alert } from '../types';

export const useSafeCityAPI = () => {
  const {
    addAlert,
    setWsConnected,
    setAlerts,
    setIntelligenceRecords,
    upsertIntelligenceRecord,
    setProviderHealth,
    setIntelligenceError,
  } = useAppStore();
  const { isAuthenticated, activeOrgId } = useAuthStore();
  const wsRef = useRef<WebSocket | null>(null);

  // Fetch tenant-isolated alerts and incident intelligence once authenticated
  useEffect(() => {
    if (!isAuthenticated || !getAccessToken()) {
      setAlerts([]);
      setIntelligenceRecords([]);
      return;
    }

    let cancelled = false;

    const fetchAlerts = async () => {
      try {
        const data = await fetchWithAuth('/api/list');
        if (cancelled) return;

        const mappedAlerts: Alert[] = (data.events || []).map((e: any, index: number) => ({
          id: e.id ? `event-${e.id}` : `initial-${index}-${Date.now()}`,
          event_id: e.id,
          camera_id: e.camera_id || 'cam-main',
          camera_name: e.camera_id || 'Main Entrance Camera',
          anomaly_type: e.event_type || e.type,
          severity: e.severity || e.intelligence?.analysis?.severity_assessment || 'high',
          confidence: 0.95,
          frame_snapshot_url: e.path || '',
          video_clip_url: e.video_path || undefined,
          bounding_boxes: [],
          status:
            e.lifecycle_status === 'resolved'
              ? 'resolved'
              : e.lifecycle_status === 'confirmed' || e.review_status === 'confirmed'
              ? 'acknowledged'
              : e.lifecycle_status === 'false_positive' || e.review_status === 'false_positive'
              ? 'false_positive'
              : 'active',
          created_at: e.timestamp || new Date().toISOString(),
          location: e.site_name || e.camera_id || 'Main Entrance',
          intelligence: e.intelligence || null,
        }));

        setAlerts(mappedAlerts);
      } catch (err) {
        console.error('Failed to fetch initial alerts:', err);
      }
    };

    const fetchIntelligence = async () => {
      try {
        const data = await fetchWithAuth('/api/intelligence/list');
        if (cancelled) return;
        setIntelligenceRecords(data.records || []);
        if (data.providers) {
          setProviderHealth({ ...data.providers, queue: data.queue });
        }
        setIntelligenceError(null);
      } catch (err: any) {
        if (!cancelled) {
          setIntelligenceError(err?.message || 'Unable to load AI Incident Intelligence');
        }
      }
    };

    fetchAlerts();
    fetchIntelligence();

    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, activeOrgId, setAlerts, setIntelligenceRecords, setProviderHealth, setIntelligenceError]);

  // Authenticated tenant-scoped WebSocket connection
  useEffect(() => {
    const token = getAccessToken();
    if (!isAuthenticated || !token) {
      setWsConnected(false);
      return;
    }

    let stopped = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    const wsBase = import.meta.env.VITE_WS_URL || 'ws://127.0.0.1:8000/ws';

    const connectWs = () => {
      if (stopped) return;
      const latestToken = getAccessToken();
      if (!latestToken) return;
      const orgParam = activeOrgId || getActiveOrgId() || '';
      const qs = new URLSearchParams({ token: latestToken });
      if (orgParam) qs.set('org_id', orgParam);

      const socket = new WebSocket(`${wsBase}?${qs.toString()}`);
      wsRef.current = socket;

      socket.onopen = () => {
        setWsConnected(true);
      };

      socket.onmessage = async (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'INCIDENT_INTELLIGENCE' && data.intelligence) {
            upsertIntelligenceRecord(data.intelligence);
            return;
          }
          if (data.type === 'NEW_ALERT' || data.event_type) {
            const signedClip = data.video_path
              ? await resolveSignedMediaUrl(data.video_path)
              : undefined;
            const newAlert: Alert = {
              id: data.event_id ? `event-${data.event_id}` : `alert-${Date.now()}`,
              event_id: data.event_id,
              camera_id: data.camera_id || 'cam-main',
              camera_name: data.camera_name || data.camera_id || 'Main Entrance Camera',
              anomaly_type: data.event_type || 'Unknown',
              severity: data.severity || 'high',
              confidence: 0.95,
              frame_snapshot_url: data.path || '',
              video_clip_url: signedClip || undefined,
              bounding_boxes: [],
              status: 'active',
              created_at: new Date().toISOString(),
              location: data.camera_id || 'Main Entrance',
            };
            addAlert(newAlert);
          }
        } catch (err) {
          console.error('Failed to parse WebSocket message', err);
        }
      };

      socket.onclose = () => {
        setWsConnected(false);
        if (!stopped) {
          reconnectTimer = setTimeout(connectWs, 15000);
        }
      };

      socket.onerror = () => {
        // Handled on close
      };
    };

    connectWs();

    return () => {
      stopped = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [isAuthenticated, activeOrgId, addAlert, setWsConnected, upsertIntelligenceRecord]);
};
