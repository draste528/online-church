import { ANALYTICS_URL } from '../config';

const SESSION_STORAGE_KEY = 'church_parishioner_session_v1';
const PAGE_LABELS = new Set([
  '/', '/login', '/register', '/cabinet', '/shop', '/orders',
  '/forgiveness', '/reflections', '/library', '/chat', '/donate', '/donations',
]);

function pageLabels(paths: string[]): string[] {
  return [...new Set(paths.map(path => path.startsWith('/orders/') ? '/orders' : path))]
    .filter(path => PAGE_LABELS.has(path));
}

export interface SessionData {
  session_id: string;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
  pages_visited: string[];
  total_donated: number;
  total_ordered: number;
  chat_questions_count: number;
  candles_lit_count: number;
  language: string;
}

function generateSessionId(): string {
  return 'sess_' + Math.random().toString(36).substring(2, 11) + '_' + Date.now();
}

class SessionTracker {
  private data: SessionData;

  constructor() {
    this.data = this.loadOrInit();
  }

  private loadOrInit(): SessionData {
    try {
      const stored = sessionStorage.getItem(SESSION_STORAGE_KEY);
      if (stored) return JSON.parse(stored);
    } catch {
      // Fallback to fresh session
    }
    const fresh: SessionData = {
      session_id: generateSessionId(),
      started_at: new Date().toISOString(),
      ended_at: new Date().toISOString(),
      duration_seconds: 0,
      pages_visited: [],
      total_donated: 0,
      total_ordered: 0,
      chat_questions_count: 0,
      candles_lit_count: 0,
      language: 'ru',
    };
    this.persist(fresh);
    return fresh;
  }

  private persist(data: SessionData): void {
    this.data = data;
    try {
      sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(data));
    } catch {
      // Ignore storage errors
    }
  }

  public recordPageView(pathname: string, language: string = 'ru'): void {
    const now = new Date();
    const started = new Date(this.data.started_at);
    const duration = Math.max(0, Math.floor((now.getTime() - started.getTime()) / 1000));


    this.persist({
      ...this.data,
      ended_at: now.toISOString(),
      duration_seconds: duration,
      pages_visited: pageLabels([...this.data.pages_visited, pathname]),
      language,
    });
  }

  public recordDonation(amount: number): void {
    this.persist({
      ...this.data,
      total_donated: Number((this.data.total_donated + amount).toFixed(2)),
    });
    this.syncWithBackend();
  }

  public recordOrder(total: number): void {
    this.persist({
      ...this.data,
      total_ordered: Number((this.data.total_ordered + total).toFixed(2)),
    });
    this.syncWithBackend();
  }

  public recordChatQuestion(): void {
    this.persist({
      ...this.data,
      chat_questions_count: this.data.chat_questions_count + 1,
    });
  }

  public recordCandleLit(): void {
    this.persist({
      ...this.data,
      candles_lit_count: this.data.candles_lit_count + 1,
    });
  }

  public syncWithBackend(): void {
    const now = new Date();
    const started = new Date(this.data.started_at);
    const duration = Math.max(0, Math.floor((now.getTime() - started.getTime()) / 1000));

    const payload = {
      ...this.data,
      ended_at: now.toISOString(),
      duration_seconds: duration,
      pages_visited: pageLabels(this.data.pages_visited),
    };

    const url = `${ANALYTICS_URL}/api/v1/analytics/sessions`;
    fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => {});
  }
}

export const sessionTracker = new SessionTracker();