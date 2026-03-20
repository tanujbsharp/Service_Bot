import { Component, OnInit, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { HttpClient } from '@angular/common/http';

interface PageChunk {
  chunk_id: string;
  content: string;
  section_heading: string;
  paragraph_index: number;
}

interface PageImage {
  image_id: string;
  filename: string;
  url: string;
}

interface PageData {
  chunks: PageChunk[];
  images: PageImage[];
  page_render: string | null;
}

interface ViewerData {
  kb_id: string;
  filename: string;
  file_type: string;
  total_pages: number;
  pages: Record<string, PageData>;
}

@Component({
  selector: 'app-viewer',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './viewer.component.html',
  styleUrls: ['./viewer.component.scss'],
})
export class ViewerComponent implements OnInit {
  kbId = '';
  currentPage = 1;
  totalPages = 0;
  filename = '';
  loading = true;
  error = '';

  viewerData: ViewerData | null = null;
  currentPageData: PageData | null = null;

  constructor(
    private route: ActivatedRoute,
    private router: Router,
    private http: HttpClient,
  ) {}

  ngOnInit(): void {
    this.kbId = this.route.snapshot.paramMap.get('kbId') || '';
    const pageParam = this.route.snapshot.queryParamMap.get('page');
    if (pageParam) {
      this.currentPage = parseInt(pageParam, 10) || 1;
    }
    if (this.kbId) {
      this.loadDocument();
    } else {
      this.error = 'No knowledge base ID provided.';
      this.loading = false;
    }
  }

  private loadDocument(): void {
    this.loading = true;
    this.http.get<ViewerData>(`/api/v1/viewer/${this.kbId}`).subscribe({
      next: (data) => {
        this.viewerData = data;
        this.filename = data.filename;
        this.totalPages = data.total_pages;
        if (this.currentPage > this.totalPages) {
          this.currentPage = this.totalPages || 1;
        }
        this.loadPage();
        this.loading = false;
      },
      error: () => {
        this.error = 'Failed to load document. It may not exist or is still processing.';
        this.loading = false;
      },
    });
  }

  private loadPage(): void {
    if (!this.viewerData) return;
    const pageKey = String(this.currentPage);
    this.currentPageData = this.viewerData.pages[pageKey] || { chunks: [], images: [], page_render: null };
  }

  goToPage(page: number): void {
    if (page < 1 || page > this.totalPages) return;
    this.currentPage = page;
    this.loadPage();
    const el = document.querySelector('.viewer-content');
    if (el) el.scrollTop = 0;
  }

  prevPage(): void {
    this.goToPage(this.currentPage - 1);
  }

  nextPage(): void {
    this.goToPage(this.currentPage + 1);
  }

  goBack(): void {
    this.router.navigate(['/chat']);
  }

  @HostListener('window:keydown', ['$event'])
  onKeyDown(event: KeyboardEvent): void {
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      this.prevPage();
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      this.nextPage();
    }
  }

}
