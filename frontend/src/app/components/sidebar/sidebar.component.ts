import { Component, OnInit, OnDestroy, EventEmitter, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { ChatSession } from '../../models/interfaces';
import { PersistenceService } from '../../services/persistence.service';

@Component({
  selector: 'app-sidebar',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './sidebar.component.html',
  styleUrls: ['./sidebar.component.scss'],
})
export class SidebarComponent implements OnInit, OnDestroy {
  @Output() sessionSelected = new EventEmitter<string>();
  @Output() newChatRequested = new EventEmitter<void>();

  sessions: ChatSession[] = [];
  searchQuery = '';
  editingId: string | null = null;
  editTitle = '';
  deleteConfirmId: string | null = null;
  activeSessionId: string | null = null;
  isDarkMode = false;
  private sub?: Subscription;

  constructor(private persistence: PersistenceService, private router: Router) {}

  ngOnInit(): void {
    this.refresh();
    const prefs = this.persistence.getPrefs();
    this.isDarkMode = prefs.theme === 'dark';
    this.applyTheme();
    this.sub = this.persistence.sessionsChanged$.subscribe(() => this.refresh());
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
  }

  refresh(): void {
    this.sessions = this.persistence.getSessions();
    this.activeSessionId = this.persistence.getActiveSessionId();
  }

  get filteredSessions(): ChatSession[] {
    if (!this.searchQuery.trim()) return this.sessions;
    const q = this.searchQuery.toLowerCase();
    return this.sessions.filter(s => s.title.toLowerCase().includes(q));
  }

  selectSession(session: ChatSession): void {
    if (this.editingId === session.session_id) return;
    this.activeSessionId = session.session_id;
    this.persistence.setActiveSessionId(session.session_id);
    this.sessionSelected.emit(session.session_id);
  }

  onNewChat(): void {
    this.newChatRequested.emit();
    // Refresh after a tick so the new session appears
    setTimeout(() => this.refresh(), 100);
  }

  startRename(session: ChatSession, event: Event): void {
    event.stopPropagation();
    this.editingId = session.session_id;
    this.editTitle = session.title;
  }

  saveRename(session: ChatSession): void {
    const newTitle = this.editTitle.trim();
    if (newTitle && newTitle !== session.title) {
      this.persistence.updateSessionMeta(session.session_id, { title: newTitle });
    }
    this.editingId = null;
    this.refresh();
  }

  cancelRename(): void {
    this.editingId = null;
  }

  onRenameKeyDown(event: KeyboardEvent, session: ChatSession): void {
    if (event.key === 'Enter') {
      event.preventDefault();
      this.saveRename(session);
    } else if (event.key === 'Escape') {
      this.cancelRename();
    }
  }

  confirmDelete(session: ChatSession, event: Event): void {
    event.stopPropagation();
    this.deleteConfirmId = session.session_id;
  }

  doDelete(session: ChatSession): void {
    this.persistence.deleteSession(session.session_id);
    this.deleteConfirmId = null;

    // If the deleted session was active, switch to first remaining or create new
    if (this.activeSessionId === session.session_id) {
      this.refresh();
      if (this.sessions.length > 0) {
        this.selectSession(this.sessions[0]);
      } else {
        this.onNewChat();
      }
    } else {
      this.refresh();
    }
  }

  cancelDelete(): void {
    this.deleteConfirmId = null;
  }

  formatDate(date: Date): string {
    const d = new Date(date);
    const now = new Date();
    const diffMs = now.getTime() - d.getTime();
    const diffMins = Math.floor(diffMs / 60000);

    if (diffMins < 1) return 'just now';
    if (diffMins < 60) return diffMins + 'm ago';
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return diffHours + 'h ago';
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays < 7) return diffDays + 'd ago';
    return d.toLocaleDateString();
  }

  toggleTheme(): void {
    this.isDarkMode = !this.isDarkMode;
    this.applyTheme();
    const prefs = this.persistence.getPrefs();
    prefs.theme = this.isDarkMode ? 'dark' : 'light';
    this.persistence.savePrefs(prefs);
  }

  goToUpload(): void {
    this.router.navigate(['/upload']);
  }

  private applyTheme(): void {
    document.documentElement.setAttribute('data-theme', this.isDarkMode ? 'dark' : 'light');
  }
}
