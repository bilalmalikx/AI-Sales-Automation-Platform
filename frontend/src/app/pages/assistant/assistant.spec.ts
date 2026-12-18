import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { signal } from '@angular/core';
import { describe,it,expect,vi,beforeEach } from 'vitest';
import { Assistant } from './assistant';
import { Assistant as AssistantService } from '../../services/assistant';

describe('Sales Assistant presentation',()=>{
 const chat={init:vi.fn(),send:vi.fn(),deleteCurrent:vi.fn(),conversations:signal([]),turns:signal<any[]>([]),current:signal(''),busy:signal(false),streaming:signal<any>(null),streamStatus:signal(''),stop:vi.fn(),loading:signal(false),actionBusy:signal(''),error:signal(''),actionError:signal(''),retryAvailable:signal(false)};
 beforeEach(()=>{
  chat.turns.set([]);chat.current.set('');vi.clearAllMocks();
  TestBed.configureTestingModule({imports:[Assistant],providers:[provideRouter([]),{provide:AssistantService,useValue:chat}]});
 });
 it('renders styled suggestions and names the actual agent frameworks',()=>{
  const f=TestBed.createComponent(Assistant);f.detectChanges();
  expect(f.nativeElement.querySelectorAll('.suggestions button').length).toBe(4);
  expect(f.nativeElement.textContent).toContain('LangChain + LangGraph');
 });
 it('renders headings and highlights while treating model HTML as text',()=>{
  chat.turns.set([{role:'assistant',content:'',reply:{presentation:{title:'Your leads',summary:'<img src=x onerror=alert(1)> **Verified count**',highlights:['3 contacts'],sections:[{heading:'Next steps',description:'Review research',bullets:['Check email']}]},evidence:[],actions:[],trace:[],mode:'ollama'}}]);
  const f=TestBed.createComponent(Assistant);f.detectChanges();
  expect(f.nativeElement.querySelector('.assistant-message h2').textContent).toBe('Your leads');
  expect(f.nativeElement.querySelector('.response-summary strong').textContent).toBe('Verified count');
  expect(f.nativeElement.querySelector('img')).toBeNull();
  expect(f.nativeElement.textContent).toContain('Local Ollama');
  expect(f.nativeElement.textContent).toContain('<img');
 });
 it('supports Enter to send and Shift Enter for multiline composition',()=>{
  const f=TestBed.createComponent(Assistant);const page=f.componentInstance;
  page.draft='Show leads';page.key(new KeyboardEvent('keydown',{key:'Enter',shiftKey:true}));expect(chat.send).not.toHaveBeenCalled();
  page.key(new KeyboardEvent('keydown',{key:'Enter'}));expect(chat.send).toHaveBeenCalledWith('Show leads');
 });
 it('restricts workspace links to known internal routes',()=>{
  const page=TestBed.createComponent(Assistant).componentInstance;
  expect(page.route('javascript:alert(1)')).toBe('/overview');expect(page.route('emails')).toBe('/emails');
 });
 it('shows analytics metrics only for an explicit analytics request',()=>{
  const reply:any={intent:'DATA_READ',presentation:{title:'Leads',summary:'Requested records',highlights:[],sections:[]},evidence:[{title:'Data',metrics:[{label:'Leads',value:'7'}],records:[]}],actions:[],trace:[],mode:'ollama'};
  chat.turns.set([{role:'assistant',content:'',reply}]);
  const f=TestBed.createComponent(Assistant);f.detectChanges();
  expect(f.nativeElement.querySelector('.chat-metrics')).toBeNull();
  chat.turns.set([{role:'assistant',content:'',reply:{...reply,intent:'ANALYTICS_REQUEST'}}]);f.detectChanges();
  expect(f.nativeElement.querySelector('.chat-metrics').textContent).toContain('7');
 });

 it('binds history deletion confirmation to the selected conversation',()=>{
  const page=TestBed.createComponent(Assistant).componentInstance;
  chat.current.set('thread-a');page.confirmHistoryDelete.set('thread-a');
  chat.current.set('thread-b');page.deleteHistory();
  expect(chat.deleteCurrent).not.toHaveBeenCalled();
  page.confirmHistoryDelete.set('thread-b');page.deleteHistory();
  expect(chat.deleteCurrent).toHaveBeenCalledOnce();
 });

});
