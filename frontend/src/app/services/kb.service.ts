import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface KbUploadResponse {
  kb_id: string;
  status: string;
}

export interface KbStatusResponse {
  status: string;
  progress_pct: number;
  stats?: {
    pages: number;
    chunks: number;
    images: number;
  };
}

@Injectable({
  providedIn: 'root'
})
export class KbService {
  private apiUrl = '/api/v1/kb';

  constructor(private http: HttpClient) {}

  upload(file: File): Observable<KbUploadResponse> {
    const formData = new FormData();
    formData.append('file', file);
    return this.http.post<KbUploadResponse>(`${this.apiUrl}/upload`, formData);
  }

  getStatus(kbId: string): Observable<KbStatusResponse> {
    return this.http.get<KbStatusResponse>(`${this.apiUrl}/${kbId}/status`);
  }

  delete(kbId: string): Observable<any> {
    return this.http.delete(`${this.apiUrl}/${kbId}`);
  }
}
