import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
import { CitationItem } from '../../models/interfaces';

@Component({
  selector: 'app-citation-chips',
  standalone: true,
  imports: [CommonModule],
  template: `
    @if (citations && citations.length > 0) {
      <div class="citations-section">
        @for (citation of citations; track citation.chunk_id) {
          <button class="citation-chip" (click)="onChipClick(citation)" [title]="getTooltip(citation)">
            <span class="chip-icon">{{ getIcon(citation) }}</span>
            <span class="chip-text">{{ getLabel(citation) }}</span>
          </button>
        }
      </div>
    }
  `,
  styles: [`
    .citations-section {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 10px;
      padding-top: 10px;
      border-top: 1px solid var(--border-light);
    }

    .citation-chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      background: var(--accent-light);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 5px 14px;
      font-size: 12px;
      font-weight: 500;
      font-family: 'Figtree', sans-serif;
      color: var(--accent);
      cursor: pointer;
      transition: all 0.2s ease;

      &:hover {
        background: var(--accent);
        color: white;
        border-color: var(--accent);
        box-shadow: 0 2px 8px rgba(124, 58, 237, 0.2);
        transform: translateY(-1px);
      }
    }

    .chip-icon {
      font-size: 13px;
    }

    .chip-text {
      white-space: nowrap;
    }
  `]
})
export class CitationChipsComponent {
  @Input() citations: CitationItem[] = [];
  @Input() kbId = '';
  @Input() docName = 'Document';

  constructor(private router: Router) {}

  onChipClick(citation: CitationItem): void {
    this.router.navigate(['/viewer', this.kbId], {
      queryParams: {
        page: citation.page,
      },
    });
  }

  getLabel(citation: CitationItem): string {
    const section = citation.section || 'N/A';
    return `${this.docName} — ${section} — Page ${citation.page}`;
  }

  getIcon(citation: CitationItem): string {
    return '\u{1F4C4}'; // 📄
  }

  getTooltip(citation: CitationItem): string {
    return `Confidence: ${Math.round(citation.confidence * 100)}%`;
  }
}
