export interface AssistantField { label: string; value: string; }
export interface AssistantRecord { id: string; title: string; route: string; fields: AssistantField[]; }
export interface AssistantEvidence { title: string; total?: number; period?: string; timezone?: string; note?: string; metrics?: AssistantField[]; records: AssistantRecord[]; }
export interface AssistantAction {
  id: string; kind: string; status: 'pending' | 'executing' | 'executed' | 'cancelled' | 'expired' | 'failed' | 'uncertain';
  expires_at: string;
  preview: { title: string; description: string; fields: AssistantField[]; route: string; };
  result: { id?: string; status?: string; route?: string; description?: string; };
}
export interface AssistantReply {
  intent?: string;
  presentation: { title: string; summary: string; highlights: string[]; sections: { heading: string; description: string; bullets: string[]; }[]; };
  evidence: AssistantEvidence[]; actions: AssistantAction[];
  trace: { name: string; status: string; duration_ms: number; }[];
  engine: string; mode: 'live' | 'local' | 'ollama'; model_calls: number; tool_calls: number;
}
export interface AssistantTurn { role: 'user' | 'assistant'; content: string; reply?: AssistantReply; }
export interface AssistantConversation { id: string; title: string; updated_at?: string; turns?: AssistantTurn[]; }
