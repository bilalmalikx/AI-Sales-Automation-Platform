import { Injectable, computed, effect, inject, signal } from '@angular/core';
import { Api } from './api';
import { Auth } from './auth';
import { AssistantAction, AssistantConversation, AssistantReply, AssistantTurn } from '../models/assistant';

@Injectable({ providedIn: 'root' })
export class Assistant {
  private api = inject(Api);
  private auth = inject(Auth);
  private epoch = 0;
  private identity: string | null = this.auth.user() ? `${this.auth.user()!.email}:${this.auth.user()!.role}` : null;
  constructor() {
    effect(() => {
      const email = this.auth.user() ? `${this.auth.user()!.email}:${this.auth.user()!.role}` : null;
      if (email !== this.identity) {
        this.controller?.abort();
        this.identity = email; this.epoch++;
        this.streaming.set(null); this.streamStatus.set(''); this.busy.set(false);
        this.conversations.set([]); this.current.set(''); this.turns.set([]);
        this.pending = null; this.retryAvailable.set(false); this.error.set(''); this.actionError.set('');
      }
    });
  }
  readonly canExecute = computed(() => this.auth.user()?.role === 'owner');
  readonly conversations = signal<AssistantConversation[]>([]);
  readonly current = signal('');
  readonly turns = signal<AssistantTurn[]>([]);
  readonly busy = signal(false);
  readonly streaming = signal<{title: string; summary: string} | null>(null);
  readonly streamStatus = signal('');
  private controller: AbortController | null = null;
  readonly loading = signal(false);
  readonly error = signal('');
  readonly actionError = signal('');
  readonly actionBusy = signal('');
  readonly retryAvailable = signal(false);
  private pending: { text: string; key: string } | null = null;

  async init(): Promise<void> {
    if (this.current()) { await this.select(this.current()); return; }
    this.loading.set(true);
    try { await this.refreshList(); }
    catch (error) { this.error.set(this.describe(error)); }
    finally { this.loading.set(false); }
  }
  private async refreshList(): Promise<void> {
    const epoch = this.epoch;
    const result = await this.api.get<{ items: AssistantConversation[] }>('assistant/conversations');
    if (epoch === this.epoch) this.conversations.set(result.items);
  }
  async select(id: string): Promise<void> {
    if (this.busy() || this.loading() || this.actionBusy()) return;
    const epoch = this.epoch;
    this.turns.set([]);
    this.loading.set(true); this.error.set('');
    try {
      const conversation = await this.api.get<AssistantConversation>(`assistant/conversations/${id}`);
      if (epoch !== this.epoch) return;
      this.current.set(id); this.turns.set(conversation.turns || []);
      this.pending = null; this.retryAvailable.set(false);
    } catch (error) { this.error.set(this.describe(error)); }
    finally { this.loading.set(false); }
  }
  async deleteCurrent(): Promise<void> {
    if (!this.current() || this.busy() || this.loading() || this.actionBusy()) return;
    this.loading.set(true);
    try {
      await this.api.delete(`assistant/conversations/${this.current()}`);
      this.current.set(''); this.turns.set([]); this.pending = null;
      this.retryAvailable.set(false); await this.refreshList();
    } catch (error) { this.error.set(this.describe(error)); }
    finally { this.loading.set(false); }
  }
  newConversation(): void {
    if (this.busy() || this.loading() || this.actionBusy()) return;
    this.current.set(''); this.turns.set([]); this.error.set(''); this.actionError.set('');
    this.pending = null; this.retryAvailable.set(false);
  }
  async send(text: string): Promise<void> {
    text = text.trim();
    if (!text || text.length > 6000 || this.busy() || this.loading() || this.actionBusy()) return;
    const retry = this.pending?.text === text;
    if (!retry) this.pending = { text, key: crypto.randomUUID() };
    const pending = this.pending!;
    const epoch = this.epoch;
    const controller = new AbortController(); this.controller = controller;
    this.streaming.set(null); this.streamStatus.set('Thinking…');
    this.busy.set(true); this.error.set(''); this.retryAvailable.set(false);
    try {
      if (!this.current()) {
        const thread = await this.api.post<AssistantConversation>('assistant/conversations');
        if (epoch !== this.epoch) return;
        this.current.set(thread.id);
      }
      if (!retry || this.turns().at(-1)?.role !== 'user') this.turns.update(turns => [...turns, { role: 'user', content: text }]);
      let completed: AssistantReply | null = null;
      await this.api.streamPost(`assistant/conversations/${this.current()}/messages/stream`, { message: pending.text, client_key: pending.key }, event => {
        if (epoch !== this.epoch) return;
        if (event.event === 'status') {
          const labels: Record<string, string> = { thinking: 'Thinking…', reading: 'Checking permitted workspace records…', preparing_preview: 'Preparing a review preview…' };
          this.streamStatus.set(labels[event.data.stage] || 'Preparing your response…');
        } else if (event.event === 'presentation') {
          if (typeof event.data.title === 'string' && typeof event.data.summary === 'string') {
            this.streaming.set({title: event.data.title, summary: event.data.summary});
            this.streamStatus.set('Responding live…');
          }
        } else if (event.event === 'reset') this.streaming.set(null);
        else if (event.event === 'error') throw new Error(event.data.message || 'The response could not be completed.');
        else if (event.event === 'done') completed = event.data.reply;
      }, controller.signal);
      if (!completed) throw new Error('The response was interrupted. Please retry.');
      const result = { reply: completed as AssistantReply };
      if (epoch !== this.epoch) return;
      // Reload persisted history: retries cannot append the same user/assistant message twice.
      const thread = await this.api.get<AssistantConversation>(`assistant/conversations/${this.current()}`);
      if (epoch !== this.epoch) return;
      this.streaming.set(null);
      this.turns.set(thread.turns || [...this.turns(), { role: 'assistant', content: '', reply: result.reply }]);
      this.pending = null; await this.refreshList();
    } catch (error) {
      if (epoch === this.epoch) {
        this.streaming.set(null);
        this.error.set(controller.signal.aborted ? 'Response stopped. You can retry this message.' : this.describe(error));
        this.retryAvailable.set(true);
      }
    } finally {
      if (epoch === this.epoch) { this.busy.set(false); this.streamStatus.set(''); this.controller = null; }
    }
  }
  stop(): void { this.controller?.abort(); }
  retry(): Promise<void> { return this.pending ? this.send(this.pending.text) : Promise.resolve(); }
  async decide(action: AssistantAction, decision: 'confirm' | 'cancel', acknowledged = false): Promise<void> {
    if (this.actionBusy() || this.busy() || this.loading() || (decision === 'confirm' && !acknowledged)) return;
    const epoch = this.epoch;
    this.actionBusy.set(action.id); this.actionError.set('');
    try {
      const updated = await this.api.post<AssistantAction>(`assistant/actions/${action.id}`, { decision, acknowledged });
      if (epoch !== this.epoch) return;
      this.turns.update(turns => turns.map(turn => turn.reply ? { ...turn, reply: { ...turn.reply, actions: turn.reply.actions.map(item => item.id === updated.id ? updated : item) } } : turn));
    } catch (error) { this.actionError.set(this.describe(error)); }
    finally { this.actionBusy.set(''); }
  }
  private describe(error: unknown): string { return error instanceof Error ? error.message : 'Something went wrong. Please try again.'; }
}
