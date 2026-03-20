import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, Subject } from 'rxjs';

export interface ChatQueryResponse {
  answer: string;
  troubleshoot_tree: Record<string, unknown> | null;
  response_tree: Record<string, unknown>[] | null;
  citations: Array<{ chunk_id: string; page: number; section: string; confidence: number }>;
  images: Array<{ image_id: string; url: string; caption: string; page: number }>;
  section_images: Array<{ image_id: string; page: number; section: string; caption?: string }>;
}

export interface StreamMessage {
  type: 'token' | 'complete' | 'error';
  content?: string;
  answer?: string;
  troubleshoot_tree?: Record<string, unknown> | null;
  response_tree?: Record<string, unknown>[] | null;
  citations?: Array<{ chunk_id: string; page: number; section: string; confidence: number }>;
  images?: Array<{ image_id: string; url: string; caption: string; page: number }>;
  section_images?: Array<{ image_id: string; page: number; section: string; caption?: string }>;
  detail?: string;
}

@Injectable({
  providedIn: 'root'
})
export class ChatService {
  private apiUrl = '/api/v1/chat';
  private ws: WebSocket | null = null;
  private streamSubject = new Subject<StreamMessage>();

  constructor(private http: HttpClient) {}

  query(message: string, kbId: string, images: string[] = []): Observable<ChatQueryResponse> {
    return this.http.post<ChatQueryResponse>(`${this.apiUrl}/query`, {
      message,
      kb_id: kbId,
      images,
    });
  }

  connectStream(): Subject<StreamMessage> {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      return this.streamSubject;
    }

    const wsUrl = `ws://${window.location.hostname}:8000/api/v1/chat/stream`;
    this.ws = new WebSocket(wsUrl);

    this.ws.onmessage = (event) => {
      const data: StreamMessage = JSON.parse(event.data);
      this.streamSubject.next(data);
    };

    this.ws.onerror = () => {
      this.streamSubject.next({ type: 'error', detail: 'WebSocket connection failed' });
    };

    this.ws.onclose = () => {
      this.ws = null;
    };

    return this.streamSubject;
  }

  sendStreamMessage(message: string, kbId: string, images: string[] = []): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ message, kb_id: kbId, images }));
    }
  }

  disconnectStream(): void {
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }
}
