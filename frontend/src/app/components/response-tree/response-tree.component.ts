import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ResponseStep, SectionImage } from '../../models/interfaces';

@Component({
  selector: 'app-response-tree',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './response-tree.component.html',
  styleUrls: ['./response-tree.component.scss'],
})
export class ResponseTreeComponent {
  @Input() steps: ResponseStep[] | null = null;
  @Input() kbId = '';
  @Input() sectionImages: SectionImage[] = [];

  checkedSteps: Set<number> = new Set();
  isCollapsed = false;
  lightboxSrc: string | null = null;
  galleryExpanded = false;

  toggleCollapse(): void {
    this.isCollapsed = !this.isCollapsed;
  }

  toggleStep(order: number): void {
    if (this.checkedSteps.has(order)) {
      this.checkedSteps.delete(order);
    } else {
      this.checkedSteps.add(order);
    }
  }

  isChecked(order: number): boolean {
    return this.checkedSteps.has(order);
  }

  get totalSteps(): number {
    return this.steps?.length || 0;
  }

  get completedSteps(): number {
    return this.checkedSteps.size;
  }

  toggleGallery(): void {
    this.galleryExpanded = !this.galleryExpanded;
  }

  getImageUrl(imgId: string): string {
    return '/api/v1/kb/' + this.kbId + '/images/' + imgId;
  }

  openLightbox(imgId: string): void {
    this.lightboxSrc = this.getImageUrl(imgId);
  }

  closeLightbox(): void {
    this.lightboxSrc = null;
  }
}
