import { Component, ViewChild, ElementRef, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
import { KbService } from '../../services/kb.service';

@Component({
  selector: 'app-upload',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './upload.component.html',
  styleUrls: ['./upload.component.scss'],
})
export class UploadComponent implements OnDestroy {
  isDragOver = false;
  isUploading = false;
  kbStatus: string | null = null;
  kbProgress = 0;
  filename = '';
  errorMessage = '';

  private pollTimer: ReturnType<typeof setInterval> | null = null;

  @ViewChild('docInput') docInputRef!: ElementRef<HTMLInputElement>;

  constructor(
    private kbService: KbService,
    private router: Router,
  ) {}

  ngOnDestroy(): void {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
    }
  }

  openFilePicker(): void {
    this.docInputRef?.nativeElement?.click();
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    if (input.files && input.files.length > 0) {
      this.uploadFile(input.files[0]);
    }
    input.value = '';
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
    if (files && files.length > 0) {
      this.uploadFile(files[0]);
    }
  }

  private uploadFile(file: File): void {
    const ext = file.name.split('.').pop()?.toLowerCase();
    if (ext !== 'pdf' && ext !== 'docx') {
      this.errorMessage = 'Only PDF and DOCX files are supported.';
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      this.errorMessage = 'File too large. Maximum size is 50MB.';
      return;
    }

    this.errorMessage = '';
    this.isUploading = true;
    this.kbProgress = 0;
    this.kbStatus = 'uploading';
    this.filename = file.name;

    this.kbService.upload(file).subscribe({
      next: (res) => {
        this.kbStatus = 'processing';
        this.startPolling(res.kb_id);
      },
      error: (err) => {
        this.isUploading = false;
        this.kbStatus = null;
        this.errorMessage = 'Upload failed: ' + (err.error?.detail || 'Unknown error');
      },
    });
  }

  private startPolling(kbId: string): void {
    if (this.pollTimer) clearInterval(this.pollTimer);

    this.pollTimer = setInterval(() => {
      this.kbService.getStatus(kbId).subscribe({
        next: (status) => {
          this.kbProgress = Math.round(status.progress_pct);
          this.kbStatus = status.status;

          if (status.status === 'ready') {
            this.isUploading = false;
            this.clearPoll();
            // Navigate to chat with this KB
            setTimeout(() => {
              this.router.navigate(['/chat'], { queryParams: { kb: kbId } });
            }, 1500);
          } else if (status.status === 'error') {
            this.isUploading = false;
            this.clearPoll();
            this.errorMessage = 'Document processing failed. Please try again.';
          }
        },
        error: () => {
          this.isUploading = false;
          this.clearPoll();
          this.errorMessage = 'Lost connection while processing.';
        },
      });
    }, 2000);
  }

  private clearPoll(): void {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }
}
