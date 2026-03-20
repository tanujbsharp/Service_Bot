import { Injectable } from '@angular/core';
import { Subject } from 'rxjs';
import { ChatMessage, ChatSession } from '../models/interfaces';

const KEYS = {
  SESSIONS: 'sb_sessions',
  SESSION_PREFIX: 'sb_session_',
  ACTIVE_SESSION: 'sb_active_session',
  PREFS: 'sb_prefs',
} as const;

const STORAGE_WARNING_THRESHOLD = 4 * 1024 * 1024; // 4MB
const STORAGE_BLOCK_THRESHOLD = 4.5 * 1024 * 1024; // 4.5MB

export interface SessionData {
  messages: ChatMessage[];
  tree_states: Record<string, unknown>;
  active_kb_id: string;
}

export interface UserPrefs {
  theme: 'light' | 'dark';
  sidebar_collapsed: boolean;
  font_size: number;
}

@Injectable({
  providedIn: 'root'
})
export class PersistenceService {
  private saveTimer: ReturnType<typeof setTimeout> | null = null;
  readonly sessionsChanged$ = new Subject<void>();

  getSessions(): ChatSession[] {
    try {
      const data = localStorage.getItem(KEYS.SESSIONS);
      return data ? JSON.parse(data) : [];
    } catch {
      return [];
    }
  }

  saveSessions(sessions: ChatSession[]): void {
    try {
      localStorage.setItem(KEYS.SESSIONS, JSON.stringify(sessions));
      this.sessionsChanged$.next();
    } catch (e) {
      console.error('Failed to save sessions:', e);
    }
  }

  getSession(sessionId: string): SessionData | null {
    try {
      const data = localStorage.getItem(KEYS.SESSION_PREFIX + sessionId);
      return data ? JSON.parse(data) : null;
    } catch {
      return null;
    }
  }

  saveSession(sessionId: string, data: SessionData): void {
    try {
      localStorage.setItem(KEYS.SESSION_PREFIX + sessionId, JSON.stringify(data));
    } catch (e) {
      console.error('Failed to save session:', e);
    }
  }

  deleteSession(sessionId: string): void {
    localStorage.removeItem(KEYS.SESSION_PREFIX + sessionId);
    const sessions = this.getSessions().filter(s => s.session_id !== sessionId);
    this.saveSessions(sessions);
  }

  getActiveSessionId(): string | null {
    return localStorage.getItem(KEYS.ACTIVE_SESSION);
  }

  setActiveSessionId(sessionId: string): void {
    localStorage.setItem(KEYS.ACTIVE_SESSION, sessionId);
  }

  getPrefs(): UserPrefs {
    try {
      const data = localStorage.getItem(KEYS.PREFS);
      return data ? JSON.parse(data) : { theme: 'light', sidebar_collapsed: false, font_size: 14 };
    } catch {
      return { theme: 'light', sidebar_collapsed: false, font_size: 14 };
    }
  }

  savePrefs(prefs: UserPrefs): void {
    localStorage.setItem(KEYS.PREFS, JSON.stringify(prefs));
  }

  debouncedSave(sessionId: string, data: SessionData, sessions: ChatSession[]): void {
    if (this.saveTimer) {
      clearTimeout(this.saveTimer);
    }
    this.saveTimer = setTimeout(() => {
      this.saveSession(sessionId, data);
      this.saveSessions(sessions);
      this.saveTimer = null;
    }, 500);
  }

  getStorageUsage(): number {
    let total = 0;
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith('sb_')) {
        total += (localStorage.getItem(key) || '').length * 2; // UTF-16
      }
    }
    return total;
  }

  isStorageWarning(): boolean {
    return this.getStorageUsage() > STORAGE_WARNING_THRESHOLD;
  }

  isStorageFull(): boolean {
    return this.getStorageUsage() > STORAGE_BLOCK_THRESHOLD;
  }

  createSession(title: string = 'New Chat', kbId: string = ''): ChatSession {
    const session: ChatSession = {
      session_id: 'sess_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8),
      title,
      kb_id: kbId,
      updated_at: new Date(),
      message_count: 0,
    };

    const sessions = this.getSessions();
    sessions.unshift(session);
    this.saveSessions(sessions);

    const sessionData: SessionData = {
      messages: [],
      tree_states: {},
      active_kb_id: kbId,
    };
    this.saveSession(session.session_id, sessionData);
    this.setActiveSessionId(session.session_id);

    return session;
  }

  updateSessionMeta(sessionId: string, updates: Partial<ChatSession>): void {
    const sessions = this.getSessions();
    const idx = sessions.findIndex(s => s.session_id === sessionId);
    if (idx >= 0) {
      Object.assign(sessions[idx], updates, { updated_at: new Date() });
      this.saveSessions(sessions);
    }
  }

  clearAll(): void {
    const keys: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith('sb_')) {
        keys.push(key);
      }
    }
    keys.forEach(k => localStorage.removeItem(k));
  }
}
