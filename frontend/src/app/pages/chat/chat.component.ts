import { Component, ViewChild, ElementRef, AfterViewChecked, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { ChatMessage, ChatSession } from '../../models/interfaces';
import { ChatService } from '../../services/chat.service';
import { PersistenceService, SessionData } from '../../services/persistence.service';
import { ResponseTreeComponent } from '../../components/response-tree/response-tree.component';
import { TroubleshootTreeComponent } from '../../components/troubleshoot-tree/troubleshoot-tree.component';
import { CitationChipsComponent } from '../../components/citation-chips/citation-chips.component';
import { MarkdownPipe } from '../../pipes/markdown.pipe';

interface ImageAttachment {
  id: string;
  file: File;
  previewUrl: string;
  base64: string;
  size: number;
}

const MAX_IMAGES = 3;
const MAX_IMAGE_SIZE = 10 * 1024 * 1024; // 10MB

@Component({
  selector: 'app-chat',
  standalone: true,
  imports: [CommonModule, FormsModule, ResponseTreeComponent, TroubleshootTreeComponent, CitationChipsComponent, MarkdownPipe],
  templateUrl: './chat.component.html',
  styleUrls: ['./chat.component.scss'],
})
export class ChatComponent implements AfterViewChecked, OnInit {
  messages: ChatMessage[] = [];
  inputText = '';
  attachments: ImageAttachment[] = [];
  isDragOver = false;
  toastMessage = '';
  activeKbId = '';
  currentSessionId = '';
  isLoading = false;
  hasNewMessages = false;
  lightboxImage: string | null = null;
  kbFilename = '';

  constructor(
    private chatService: ChatService,
    private persistence: PersistenceService,
    private route: ActivatedRoute,
  ) {}
  private toastTimer: ReturnType<typeof setTimeout> | null = null;
  private shouldScroll = true;
  userScrolledUp = false;

  ngOnInit(): void {
    this.loadOrCreateSession();

    // Pick up kb_id from query params (coming from upload page)
    this.route.queryParams.subscribe(params => {
      if (params['kb'] && params['kb'] !== this.activeKbId) {
        this.activeKbId = params['kb'];
        this.persistState();
      }
    });
  }

  private loadOrCreateSession(): void {
    try {
      const activeId = this.persistence.getActiveSessionId();
      if (activeId) {
        const data = this.persistence.getSession(activeId);
        if (data) {
          this.currentSessionId = activeId;
          this.messages = data.messages;
          this.activeKbId = data.active_kb_id || '';
          this.shouldScroll = true;
          return;
        }
      }
    } catch {
      // Corrupt data — fall through to create new session
    }
    const session = this.persistence.createSession();
    this.currentSessionId = session.session_id;
    this.messages = [];
    this.activeKbId = '';
  }

  private persistState(): void {
    if (!this.currentSessionId) return;

    if (this.persistence.isStorageFull()) {
      this.showToast('Storage full — older conversations may need to be deleted.');
      return;
    }
    if (this.persistence.isStorageWarning()) {
      this.showToast('Storage getting full. Consider deleting old conversations.');
    }

    const data: SessionData = {
      messages: this.messages,
      tree_states: {},
      active_kb_id: this.activeKbId,
    };
    const sessions = this.persistence.getSessions();
    this.persistence.debouncedSave(this.currentSessionId, data, sessions);
    this.persistence.updateSessionMeta(this.currentSessionId, {
      message_count: this.messages.length,
    });
  }

  @ViewChild('messageList') messageListRef!: ElementRef<HTMLDivElement>;
  @ViewChild('chatTextarea') textareaRef!: ElementRef<HTMLTextAreaElement>;
  @ViewChild('fileInput') fileInputRef!: ElementRef<HTMLInputElement>;

  ngAfterViewChecked(): void {
    if (this.shouldScroll) {
      this.scrollToBottom();
      this.shouldScroll = false;
    }
  }

  onScroll(): void {
    const el = this.messageListRef?.nativeElement;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
    this.userScrolledUp = !atBottom;
    if (atBottom) {
      this.hasNewMessages = false;
    }
  }

  sendMessage(): void {
    const text = this.inputText.trim();
    const hasImages = this.attachments.length > 0;
    if (!text && !hasImages) return;

    const userMsg: ChatMessage = {
      id: this.generateId(),
      role: 'user',
      content: text,
      images: this.attachments.map(a => a.base64),
      timestamp: new Date(),
    };

    this.messages.push(userMsg);
    this.inputText = '';
    this.clearAttachments();
    this.resetTextarea();
    this.shouldScroll = true;
    this.persistState();

    // Auto-title session from first user message
    if (this.messages.filter(m => m.role === 'user').length === 1) {
      const title = text.length > 40 ? text.substring(0, 40) + '...' : text;
      this.persistence.updateSessionMeta(this.currentSessionId, { title });
    }

    // Call backend chat service
    this.isLoading = true;
    this.chatService.query(text, this.activeKbId, userMsg.images || []).subscribe({
      next: (response) => {
        this.isLoading = false;
        const botMsg: ChatMessage = {
          id: this.generateId(),
          role: 'bot',
          content: response.answer,
          timestamp: new Date(),
          troubleshoot_tree: response.troubleshoot_tree as any,
          response_tree: response.response_tree as any,
          citations: response.citations,
          section_images: response.section_images || [],
        };
        this.messages.push(botMsg);
        this.shouldScroll = true;
        if (this.userScrolledUp) {
          this.hasNewMessages = true;
        }
        this.persistState();
      },
      error: () => {
        this.isLoading = false;
        const botMsg: ChatMessage = {
          id: this.generateId(),
          role: 'bot',
          content: 'Sorry, something went wrong. Please try again.',
          timestamp: new Date(),
        };
        this.messages.push(botMsg);
        this.shouldScroll = true;
        this.persistState();
      },
    });
  }

  onKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.sendMessage();
    }
  }

  onInput(): void {
    this.autoResizeTextarea();
  }

  // --- Image handling ---

  onPaste(event: ClipboardEvent): void {
    const items = event.clipboardData?.items;
    if (!items) return;

    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.type.startsWith('image/')) {
        event.preventDefault();
        const file = item.getAsFile();
        if (file) {
          this.addImageFile(file);
        }
        return;
      }
    }
  }

  onDragOver(event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.isDragOver = true;
  }

  onDragLeave(event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.isDragOver = false;
  }

  onDrop(event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.isDragOver = false;

    const files = event.dataTransfer?.files;
    if (!files) return;

    for (let i = 0; i < files.length; i++) {
      this.addImageFile(files[i]);
    }
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    if (!input.files) return;

    for (let i = 0; i < input.files.length; i++) {
      this.addImageFile(input.files[i]);
    }
    input.value = '';
  }

  openFilePicker(): void {
    this.fileInputRef?.nativeElement?.click();
  }

  removeAttachment(id: string): void {
    const idx = this.attachments.findIndex(a => a.id === id);
    if (idx >= 0) {
      URL.revokeObjectURL(this.attachments[idx].previewUrl);
      this.attachments.splice(idx, 1);
    }
  }

  formatFileSize(bytes: number): string {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  }

  get isSendDisabled(): boolean {
    return !this.inputText.trim() && this.attachments.length === 0;
  }

  formatTime(date: Date): string {
    return new Date(date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  private addImageFile(file: File): void {
    if (!file.type.startsWith('image/')) {
      this.showToast('Only image files supported');
      return;
    }

    if (file.size > MAX_IMAGE_SIZE) {
      this.showToast('Image too large (max 10MB)');
      return;
    }

    if (this.attachments.length >= MAX_IMAGES) {
      this.showToast('Maximum 3 images per message');
      return;
    }

    const previewUrl = URL.createObjectURL(file);
    const reader = new FileReader();
    reader.onload = () => {
      const base64 = reader.result as string;
      this.attachments.push({
        id: 'att_' + Date.now() + '_' + Math.random().toString(36).substring(2, 6),
        file,
        previewUrl,
        base64,
        size: file.size,
      });
    };
    reader.readAsDataURL(file);
  }

  private clearAttachments(): void {
    for (const att of this.attachments) {
      URL.revokeObjectURL(att.previewUrl);
    }
    this.attachments = [];
  }

  private showToast(message: string): void {
    this.toastMessage = message;
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      this.toastMessage = '';
    }, 4000);
  }

  private scrollToBottom(): void {
    if (this.userScrolledUp) return;
    const el = this.messageListRef?.nativeElement;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }

  private autoResizeTextarea(): void {
    const textarea = this.textareaRef?.nativeElement;
    if (!textarea) return;
    textarea.style.height = 'auto';
    const lineHeight = 24;
    const maxRows = 6;
    const maxHeight = lineHeight * maxRows;
    textarea.style.height = Math.min(textarea.scrollHeight, maxHeight) + 'px';
  }

  private resetTextarea(): void {
    const textarea = this.textareaRef?.nativeElement;
    if (textarea) {
      textarea.style.height = 'auto';
    }
  }

  openLightbox(imageSrc: string): void {
    this.lightboxImage = imageSrc;
  }

  closeLightbox(): void {
    this.lightboxImage = null;
  }

  scrollToBottomForce(): void {
    this.userScrolledUp = false;
    this.hasNewMessages = false;
    const el = this.messageListRef?.nativeElement;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }

  switchSession(sessionId: string): void {
    const data = this.persistence.getSession(sessionId);
    if (data) {
      this.currentSessionId = sessionId;
      this.messages = data.messages;
      this.activeKbId = data.active_kb_id || '';
      this.persistence.setActiveSessionId(sessionId);
      this.shouldScroll = true;
    }
  }

  startNewChat(kbId: string = ''): void {
    const session = this.persistence.createSession('New Chat', kbId);
    this.currentSessionId = session.session_id;
    this.messages = [];
    this.activeKbId = kbId;
    this.shouldScroll = true;
  }

  clearChatHistory(): void {
    if (this.messages.length === 0) return;
    this.messages = [];
    this.persistState();
    this.persistence.updateSessionMeta(this.currentSessionId, {
      title: 'New Chat',
      message_count: 0,
    });
  }

  private generateId(): string {
    return 'msg_' + Date.now() + '_' + Math.random().toString(36).substring(2, 9);
  }
}
