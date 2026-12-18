import { TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { Api } from './api';
import { Auth } from './auth';
import { signal } from '@angular/core';
import { Assistant } from './assistant';
import { AssistantAction } from '../models/assistant';

describe('Sales Assistant confirmations and retries', () => {
 let chat: Assistant;
 const api = { get: vi.fn(), post: vi.fn(), delete: vi.fn(), streamPost: vi.fn() };
 const identity = signal<any>(null);
 const action = { id:'action-1', kind:'create_campaign', status:'pending', expires_at:'2099-01-01T00:00:00Z', preview:{title:'Create campaign', description:'Review',fields:[],route:'campaigns'},result:{} } as AssistantAction;
 beforeEach(() => {
  vi.resetAllMocks();identity.set(null);
  TestBed.configureTestingModule({providers:[{provide:Api,useValue:api},{provide:Auth,useValue:{user:identity}}]});
  chat=TestBed.inject(Assistant);
 });
 it('clears private chat state when the signed-in account changes',()=>{
  chat.current.set('private-thread');chat.turns.set([{role:'user',content:'Private conversation'}]);
  identity.set({email:'other@example.com'});TestBed.tick();
  expect(chat.current()).toBe('');expect(chat.turns()).toEqual([]);
 });
 it('does not execute without explicit acknowledgement', async()=>{
  await chat.decide(action,'confirm',false);
  expect(api.post).not.toHaveBeenCalled();
 });
 it('keeps a stable request key on retry and reloads durable history', async()=>{
  api.post.mockResolvedValueOnce({id:'thread'});
  api.streamPost.mockRejectedValueOnce(new Error('Temporary failure')).mockImplementationOnce(async (_path,_body,onEvent)=>onEvent({event:'done',data:{reply:{}}}));
  api.get.mockResolvedValueOnce({turns:[{role:'user',content:'Show leads'},{role:'assistant',content:'Results'}]}).mockResolvedValueOnce({items:[]});
  await chat.send('Show leads');
  expect(chat.error()).toBe('Temporary failure');expect(chat.retryAvailable()).toBe(true);
  const key=api.streamPost.mock.calls[0][1].client_key;
  await chat.retry();
  expect(api.streamPost.mock.calls[1][1].client_key).toBe(key);
  expect(chat.turns().length).toBe(2);expect(chat.busy()).toBe(false);
 });
 it('updates confirmation status without duplicating an action',async()=>{
  chat.turns.set([{role:'assistant',content:'',reply:{presentation:{title:'Preview',summary:'',highlights:[],sections:[]},evidence:[],actions:[action],trace:[],engine:'LangGraph',mode:'local',model_calls:1,tool_calls:1}}]);
  api.post.mockResolvedValue({...action,status:'executed'});
  await chat.decide(action,'confirm',true);
  expect(api.post).toHaveBeenCalledWith('assistant/actions/action-1',{decision:'confirm',acknowledged:true});
  expect(chat.turns()[0].reply?.actions[0].status).toBe('executed');
 });
 it('bounds input and blocks overlapping operations',async()=>{
  await chat.send('x'.repeat(6001));chat.busy.set(true);await chat.send('Show leads');
  expect(api.post).not.toHaveBeenCalled();
 });
 it('preserves a failed confirmation for inspection rather than claiming success',async()=>{
  api.post.mockRejectedValue(new Error('Expired preview'));
  await chat.decide(action,'confirm',true);
  expect(chat.actionError()).toBe('Expired preview');expect(chat.actionBusy()).toBe('');
 });
 it('clears private state when the same account changes role',()=>{
  identity.set({email:'owner@example.com',role:'owner'});TestBed.tick();
  chat.current.set('private-thread');chat.turns.set([{role:'user',content:'Owner history'}]);
  identity.set({email:'owner@example.com',role:'member'});TestBed.tick();
  expect(chat.current()).toBe('');expect(chat.turns()).toEqual([]);
 });
 it('deletes owned history and refreshes the list',async()=>{
  chat.current.set('thread');chat.turns.set([{role:'user',content:'hi'}]);
  api.delete.mockResolvedValue(undefined);api.get.mockResolvedValue({items:[]});
  await chat.deleteCurrent();
  expect(api.delete).toHaveBeenCalledWith('assistant/conversations/thread');
  expect(chat.current()).toBe('');expect(chat.turns()).toEqual([]);
 });

 it('only offers execution controls to a known owner role',()=>{
  expect(chat.canExecute()).toBe(false);
  identity.set({email:'owner@example.com',role:'owner'});expect(chat.canExecute()).toBe(true);
  identity.set({email:'owner@example.com',role:'member'});expect(chat.canExecute()).toBe(false);
 });

 it('shows live snapshots and replaces them with the persisted reply',async()=>{
  api.post.mockResolvedValueOnce({id:'thread'});
  api.streamPost.mockImplementationOnce(async (_path,_body,onEvent)=>{
   onEvent({event:'presentation',data:{title:'Live answer',summary:'First sentence.'}});
   expect(chat.streaming()?.summary).toBe('First sentence.');
   onEvent({event:'done',data:{reply:{}}});
  });
  api.get.mockResolvedValueOnce({turns:[{role:'assistant',content:'Saved answer'}]}).mockResolvedValueOnce({items:[]});
  await chat.send('Explain lead generation');
  expect(chat.streaming()).toBeNull();expect(chat.turns()[0].content).toBe('Saved answer');
 });
 it('can stop the current stream without claiming completion',async()=>{
  api.post.mockResolvedValueOnce({id:'thread'});
  api.streamPost.mockImplementationOnce(async (_path,_body,_onEvent,signal)=>{
   chat.stop();expect(signal.aborted).toBe(true);throw new DOMException('Stopped','AbortError');
  });
  await chat.send('Explain lead generation');
  expect(chat.error()).toContain('Response stopped');expect(chat.retryAvailable()).toBe(true);
  expect(chat.streaming()).toBeNull();expect(chat.busy()).toBe(false);
 });

 it('discards the provisional response if streaming fails',async()=>{
  api.post.mockResolvedValueOnce({id:'thread'});
  api.streamPost.mockImplementationOnce(async (_path,_body,onEvent)=>{
   onEvent({event:'presentation',data:{title:'Draft',summary:'Provisional text.'}});
   onEvent({event:'error',data:{message:'Model stopped'}});
  });
  await chat.send('Explain lead generation');
  expect(chat.streaming()).toBeNull();expect(chat.error()).toBe('Model stopped');
  expect(chat.turns().filter(turn=>turn.role==='assistant')).toEqual([]);
 });

});
