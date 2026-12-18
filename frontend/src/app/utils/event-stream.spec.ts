import { describe, expect, it } from 'vitest';
import { readEventStream } from './event-stream';

describe('Live SSE transport', () => {
  it('decodes byte-split Unicode, CRLF and heartbeats without losing events', async () => {
    const input = ': ping\r\n\r\nevent: presentation\r\ndata: {"summary":"سلام 🌍"}\r\n\r\nevent: done\r\ndata: {"ok":true}\r\n\r\n';
    const bytes = new TextEncoder().encode(input);
    const stream = new ReadableStream<Uint8Array>({ start(controller) { for (const byte of bytes) controller.enqueue(new Uint8Array([byte])); controller.close(); } });
    const events: any[] = [];
    await readEventStream(stream, event => events.push(event));
    expect(events.map(item => item.event)).toEqual(['presentation', 'done']);
    expect(events[0].data.summary).toBe('سلام 🌍');
  });
  it('rejects truncated frames instead of reporting a completed answer', async () => {
    const stream = new ReadableStream<Uint8Array>({ start(controller) { controller.enqueue(new TextEncoder().encode('event: done\ndata: {')); controller.close(); } });
    await expect(readEventStream(stream, () => {})).rejects.toThrow('interrupted');
  });
});
