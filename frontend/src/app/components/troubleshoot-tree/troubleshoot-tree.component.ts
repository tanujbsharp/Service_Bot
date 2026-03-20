import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { TreeNode, SectionImage } from '../../models/interfaces';

@Component({
  selector: 'app-troubleshoot-tree',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './troubleshoot-tree.component.html',
  styleUrls: ['./troubleshoot-tree.component.scss'],
})
export class TroubleshootTreeComponent {
  @Input() tree: TreeNode | null = null;
  @Input() kbId = '';
  @Input() sectionImages: SectionImage[] = [];

  expandedNodes: Set<string> = new Set();
  nodeResults: Map<string, 'pass' | 'fail'> = new Map();
  isCollapsed = false;
  galleryExpanded = false;
  lightboxSrc: string | null = null;

  toggleCollapse(): void {
    this.isCollapsed = !this.isCollapsed;
  }

  isExpanded(nodeId: string): boolean {
    return this.expandedNodes.has(nodeId);
  }

  toggleNode(nodeId: string): void {
    if (this.expandedNodes.has(nodeId)) {
      this.expandedNodes.delete(nodeId);
    } else {
      this.expandedNodes.add(nodeId);
    }
  }

  markPass(node: TreeNode): void {
    this.nodeResults.set(node.id, 'pass');
    if (node.pass_next) {
      this.expandedNodes.add(node.pass_next);
    }
  }

  markFail(node: TreeNode): void {
    this.nodeResults.set(node.id, 'fail');
    if (node.fail_next) {
      this.expandedNodes.add(node.fail_next);
    }
  }

  getResult(nodeId: string): 'pass' | 'fail' | null {
    return this.nodeResults.get(nodeId) || null;
  }

  findNode(root: TreeNode, id: string): TreeNode | null {
    if (root.id === id) return root;
    for (const child of root.children || []) {
      const found = this.findNode(child, id);
      if (found) return found;
    }
    return null;
  }

  getAllNodes(node: TreeNode): TreeNode[] {
    const nodes: TreeNode[] = [node];
    for (const child of node.children || []) {
      nodes.push(...this.getAllNodes(child));
    }
    return nodes;
  }

  isLeaf(node: TreeNode): boolean {
    return (!node.children || node.children.length === 0) && !node.pass_next && !node.fail_next;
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
