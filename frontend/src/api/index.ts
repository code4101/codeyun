import axios from 'axios';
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

// Request interceptor for API calls
api.interceptors.request.use(
  (config) => {
    browserDiagnosticRequestStarted(config);
    const token = localStorage.getItem('token');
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

// Response interceptor for auto-refresh
let isRefreshing = false;
let failedQueue: any[] = [];
let refreshSession: (() => Promise<string | null>) | undefined;

/** The host supplies session recovery before it starts authentication or navigation. */
export function configureSessionRefresh(refresh: () => Promise<string | null>) {
  refreshSession = refresh;
}

const processQueue = (error: any, token: string | null = null) => {
  failedQueue.forEach(prom => {
    if (error) {
      prom.reject(error);
    } else {
      prom.resolve(token);
    }
  });
  
  failedQueue = [];
};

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
    const originalRequest = error.config;
    
    // Check if error is 401 and request was not a retry
    if (error.response?.status === 401 && originalRequest && !originalRequest._retry && refreshSession) {
      
      // If it's the login or refresh endpoint itself that failed, don't loop
      if (originalRequest.url?.includes('/auth/login') || originalRequest.url?.includes('/auth/refresh')) {
        return Promise.reject(error);
      }

      originalRequest._retry = true;
      if (isRefreshing) {
        return new Promise(function(resolve, reject) {
          failedQueue.push({resolve, reject});
        }).then(token => {
          originalRequest.headers['Authorization'] = 'Bearer ' + token;
          return api(originalRequest);
        }).catch(err => {
          return Promise.reject(err);
        });
      }

      isRefreshing = true;

      try {
        const token = await refreshSession();
        if (token) {
          processQueue(null, token);
          originalRequest.headers['Authorization'] = 'Bearer ' + token;
          return api(originalRequest);
        }
        
        // If refresh failed
        processQueue(error, null);
        return Promise.reject(error);
        
      } catch (err) {
        processQueue(err, null);
        return Promise.reject(err);
      } finally {
        isRefreshing = false;
      }
    }

    return Promise.reject(error);
  }
);
export default api;
