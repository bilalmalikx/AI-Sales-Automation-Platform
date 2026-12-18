import { Component, ElementRef, OnInit, effect, inject, signal, viewChild } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Assistant as AssistantService } from '../../services/assistant';
import { AssistantAction } from '../../models/assistant';
import { PageHeader } from '../../shared/page-header/page-header';

@Component({
  selector: 'app-assistant',
  standalone: true,
  imports: [FormsModule, DatePipe, RouterLink, PageHeader],
  templateUrl: './assistant.html',
  styleUrl: './assistant.css',
})
export class Assistant implements OnInit {
  readonly chat = inject(AssistantService);
  draft = '';
  readonly confirmHistoryDelete = signal('');
  readonly acknowledged = signal<Record<string, boolean>>({});
  readonly messages = viewChild<ElementRef<HTMLElement>>('messages');
  readonly suggestions = [
    { title: 'A quick workspace update', text: 'Summarize today’s leads, sent emails, replies and meetings.' },
    { title: 'Find the right contacts', text: 'Show my latest leads with their email and app research status.' },
    { title: 'Discover opportunities', text: 'Prepare a search for 10 restaurants in London, UK. Show the cost and ask me before starting.' },
    { title: 'Keep conversations moving', text: 'Show scheduled follow-ups and interested inbox replies.' },
  ];
  constructor() {
    effect(() => {
      this.chat.turns(); this.chat.busy();
      setTimeout(() => { const element = this.messages()?.nativeElement; if (element) element.scrollTop = element.scrollHeight; }, 0);
    });
  }
  ngOnInit(): void { void this.chat.init(); }
  send(text = this.draft): void {
    if (!text.trim() || this.chat.busy() || this.chat.loading() || text.length > 6000) return;
    this.draft = ''; void this.chat.send(text);
  }
  key(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); this.send(); }
  }
  deleteHistory(): void {
    if (this.confirmHistoryDelete() !== this.chat.current()) return;
    this.confirmHistoryDelete.set('');
    void this.chat.deleteCurrent();
  }
  acknowledge(id: string, checked: boolean): void { this.acknowledged.update(value => ({ ...value, [id]: checked })); }
  decide(action: AssistantAction, decision: 'confirm' | 'cancel'): void {
    void this.chat.decide(action, decision, !!this.acknowledged()[action.id]);
  }
  parts(text: string): { text: string; strong: boolean }[] {
    return text.split(/(\*\*[^*]+\*\*)/g).map(part => ({ text: part.startsWith('**') && part.endsWith('**') ? part.slice(2, -2) : part, strong: part.startsWith('**') && part.endsWith('**') }));
  }
  route(value: string): string {
    return '/' + (['leads', 'campaigns', 'emails', 'inbox', 'meetings', 'followups', 'discovery', 'workflow', 'overview'].includes(value) ? value : 'overview');
  }
  expired(action: AssistantAction): boolean { return Date.parse(action.expires_at) <= Date.now(); }
}
