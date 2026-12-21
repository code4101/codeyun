import axios, { type InternalAxiosRequestConfig } from 'axios';
import { isBootPerfEnabled } from '@/utils/bootPerf';
import { browserDiagnosticTag, browserDiagnosticResponse, browserDiagnosticRequestFailure, browserDiagnosticRequestStarted, browserDiagnosticRequestDuration } from '@/utils/browserDiagnostics';

export const getDeviceEntryPath = (entryId: string, path = '') => {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `/device-entries/${entryId}${normalizedPath}`;
};

export const DEFAULT_API_TIMEOUT_MS = 30_000;

// 公网请求经隧道回源，统一容忍 30 秒传输长尾；耗时任务可单独覆盖。
const api = axios.create({
  baseURL: '/api', // Proxied to http://127.0.0.1:8000 via Vite proxy or similar
  timeout: DEFAULT_API_TIMEOUT_MS,
});

function timeoutMessage(milliseconds: number | undefined): string {
  const seconds = Math.max(1, Math.round((milliseconds || DEFAULT_API_TIMEOUT_MS) / 1000));
  if (seconds < 60) return `请求超过 ${seconds} 秒仍未完成，请稍后重试`;
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `请求超过 ${minutes} 分钟仍未完成，请稍后重试`;
}

type SessionRequest = InternalAxiosRequestConfig & { _retry?: boolean; _sessionGeneration?: number };
let getSessionGeneration: (() => number) | undefined;
let contextSessionToken: string | null = null;

/** Embedded pages use this when third-party storage does not expose the host session. */
export function setContextSessionToken(token: string | null) {
  contextSessionToken = token;
}

function readSessionToken(): string | null {
  if (contextSessionToken) return contextSessionToken;
  try {
    return localStorage.getItem('token');
  } catch {
    return null;
  }
}

// Request interceptor for API calls
api.interceptors.request.use(
  (config: SessionRequest) => {
    const generation = getSessionGeneration?.();
    if (config._retry && config._sessionGeneration !== generation) {
      throw new Error('当前账号已切换，请重新操作。');
    }
    config._sessionGeneration = generation;
    browserDiagnosticRequestStarted(config);
    const token = readSessionToken();
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    if (isBootPerfEnabled()) {
      config.headers['X-CodeYun-BootPerf'] = '1';
    }
    if (browserDiagnosticTag) config.headers['X-CodeYun-Debug-Browser'] = browserDiagnosticTag;
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

let refreshSession: (() => Promise<string | null>) | undefined;
let refreshInFlight: { generation: number | undefined; request: Promise<string | null> } | undefined;

/** The host supplies session recovery before it starts authentication or navigation. */
export function configureSessionRefresh(refresh: () => Promise<string | null>, generation: () => number) {
  refreshSession = refresh;
  getSessionGeneration = generation;
}

function renewSession(refresh: () => Promise<string | null>, generation: number | undefined) {
  if (refreshInFlight && refreshInFlight.generation === generation) return refreshInFlight.request;
  const request = Promise.resolve().then(() => generation === getSessionGeneration?.() ? refresh() : null).finally(() => {
    if (refreshInFlight?.request === request) refreshInFlight = undefined;
  });
  refreshInFlight = { generation, request };
  return request;
}

api.interceptors.response.use(
  (response) => {
    browserDiagnosticResponse(response.headers['x-codeyun-browser-diagnostics'], { path: response.config.url || '', status: response.status, durationMs: browserDiagnosticRequestDuration(response.config) });
    return response;
  },
  async (error) => {
    if (error.response) browserDiagnosticResponse(error.response.headers['x-codeyun-browser-diagnostics']);
    browserDiagnosticRequestFailure(error.config?.url || '', error.code, error.response?.status, browserDiagnosticRequestDuration(error.config));
    if ((error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') && !error.response) {
      error.message = timeoutMessage(error.config?.timeout);
    }
    const request = error.config as SessionRequest | undefined;
    const generation = getSessionGeneration?.();
    if (error.response?.status !== 401 || !request || request._retry || !refreshSession
      || request._sessionGeneration !== generation
      || request.url?.includes('/auth/login') || request.url?.includes('/auth/refresh')) {
      return Promise.reject(error);
    }
    request._retry = true;
    const token = await renewSession(refreshSession, generation);
    if (token && generation === getSessionGeneration?.()) {
      request.headers.Authorization = `Bearer ${token}`;
      return api(request);
    }
    return Promise.reject(error);
  }
);
export default api;
