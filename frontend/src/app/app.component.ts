import { Component, ViewChild } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { SidebarComponent } from './components/sidebar/sidebar.component';
import { ChatComponent } from './pages/chat/chat.component';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, SidebarComponent],
  template: `
    <div class="app-shell">
      <aside class="sidebar">
        <app-sidebar
          (sessionSelected)="onSessionSelected($event)"
          (newChatRequested)="onNewChat()"
        ></app-sidebar>
      </aside>
      <main class="main-content">
        <router-outlet (activate)="onRouterActivate($event)"></router-outlet>
      </main>
    </div>
  `,
  styleUrl: './app.component.scss'
})
export class AppComponent {
  title = 'ServiceBot AI';
  @ViewChild(SidebarComponent) sidebar!: SidebarComponent;
  private chatComponent: ChatComponent | null = null;

  onRouterActivate(component: unknown): void {
    if (component instanceof ChatComponent) {
      this.chatComponent = component;
    }
  }

  onSessionSelected(sessionId: string): void {
    this.chatComponent?.switchSession(sessionId);
  }

  onNewChat(): void {
    this.chatComponent?.startNewChat();
    setTimeout(() => this.sidebar?.refresh(), 100);
  }
}
