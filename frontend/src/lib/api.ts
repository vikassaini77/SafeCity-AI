// src/lib/api.ts
export const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

const TOKEN_KEY = 'safecity-token';
const REFRESH_KEY = 'safecity-refresh-token';
const ORG_KEY = 'safecity-org-id';

const signedMediaCache = new Map<string, { url: string; expiresAt: number }>();
let refreshInFlight: Promise<string | null> | null = null;

export function getAccessToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

export function getActiveOrgId(): string | null {
  return localStorage.getItem(ORG_KEY);
}

export function setAuthTokens(accessToken: string, refreshToken?: string | null, orgId?: string | null) {
  localStorage.setItem(TOKEN_KEY, accessToken);
  if (refreshToken) {
    localStorage.setItem(REFRESH_KEY, refreshToken);
  }
  if (orgId !== undefined) {
    if (orgId) {
      localStorage.setItem(ORG_KEY, orgId);
    } else {
      localStorage.removeItem(ORG_KEY);
    }
  }
}

export function clearAuthTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(ORG_KEY);
  signedMediaCache.clear();
}

async function tryRefreshAccessToken(): Promise<string | null> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return null;

  if (refreshInFlight) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    try {
      const res = await fetch(`${API_URL}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) {
        clearAuthTokens();
        window.dispatchEvent(new Event('safecity:auth-expired'));
        return null;
      }
      const data = await res.json();
      if (data.access_token) {
        setAuthTokens(data.access_token, data.refresh_token);
        return data.access_token as string;
      }
      return null;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

export async function rawFetchWithAuth(endpoint: string, options: RequestInit = {}): Promise<Response> {
  const url = endpoint.startsWith('http') ? endpoint : `${API_URL}${endpoint}`;

  const buildHeaders = (overrideToken?: string | null) => {
    const headers = new Headers(options.headers || {});
    if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    const token = overrideToken ?? getAccessToken();
    if (token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    const orgId = getActiveOrgId();
    if (orgId && !headers.has('X-Organization-Id')) {
      headers.set('X-Organization-Id', orgId);
    }
    return headers;
  };

  let response = await fetch(url, {
    ...options,
    headers: buildHeaders(),
  });

  if (
    response.status === 401 &&
    !endpoint.includes('/api/auth/login') &&
    !endpoint.includes('/api/auth/register') &&
    !endpoint.includes('/api/auth/refresh')
  ) {
    const newToken = await tryRefreshAccessToken();
    if (newToken) {
      response = await fetch(url, {
        ...options,
        headers: buildHeaders(newToken),
      });
    } else if (getAccessToken()) {
      clearAuthTokens();
      window.dispatchEvent(new Event('safecity:auth-expired'));
    }
  }

  return response;
}

export async function fetchWithAuth(endpoint: string, options: RequestInit = {}) {
  const response = await rawFetchWithAuth(endpoint, options);

  if (!response.ok) {
    let errorMessage = `HTTP ${response.status}`;
    try {
      const errorData = await response.json();
      errorMessage = errorData.detail || errorData.message || errorMessage;
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(errorMessage);
  }

  if (response.status === 204) {
    return null;
  }
  return response.json();
}

export async function downloadWithAuth(endpoint: string, filename: string) {
  const response = await rawFetchWithAuth(endpoint, { method: 'GET' });
  if (!response.ok) {
    let msg = `Download failed (HTTP ${response.status})`;
    try {
      const err = await response.json();
      msg = err.detail || msg;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function resolveSignedMediaUrl(mediaPath?: string | null): Promise<string | null> {
  if (!mediaPath) return null;
  if (
    mediaPath.startsWith('http://') ||
    mediaPath.startsWith('https://') ||
    mediaPath.startsWith('blob:') ||
    mediaPath.startsWith('data:')
  ) {
    return mediaPath;
  }
  if (mediaPath.includes('/api/media/') && mediaPath.includes('sig=')) {
    return `${API_URL}${mediaPath}`;
  }

  if (mediaPath.startsWith('/events/') || mediaPath.startsWith('events/')) {
    const cached = signedMediaCache.get(mediaPath);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.url;
    }
    try {
      const data = await fetchWithAuth(`/api/media/sign?path=${encodeURIComponent(mediaPath)}`);
      if (data?.signed_url) {
        const fullUrl = `${API_URL}${data.signed_url}`;
        signedMediaCache.set(mediaPath, {
          url: fullUrl,
          expiresAt: Date.now() + 180_000,
        });
        return fullUrl;
      }
    } catch {
      return null;
    }
  }

  return `${API_URL}${mediaPath.startsWith('/') ? '' : '/'}${mediaPath}`;
}

export async function fetchProtectedBlobUrl(endpoint: string): Promise<string | null> {
  try {
    const res = await rawFetchWithAuth(endpoint, { method: 'GET' });
    if (!res.ok) return null;
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  } catch {
    return null;
  }
}
