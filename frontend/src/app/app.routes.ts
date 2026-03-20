import { Routes } from '@angular/router';
import { ChatComponent } from './pages/chat/chat.component';
import { UploadComponent } from './pages/upload/upload.component';
import { ViewerComponent } from './pages/viewer/viewer.component';

export const routes: Routes = [
  { path: '', redirectTo: 'upload', pathMatch: 'full' },
  { path: 'upload', component: UploadComponent },
  { path: 'chat', component: ChatComponent },
  { path: 'viewer/:kbId', component: ViewerComponent },
  { path: '**', redirectTo: 'upload' },
];
