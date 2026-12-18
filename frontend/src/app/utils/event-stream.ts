export interface AssistantStreamEvent { event: string; data: any; }

/** Parse UTF-8 SSE across arbitrary transport boundaries; never interpret streamed HTML. */
export async function readEventStream(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: AssistantStreamEvent) => void,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  const dispatch = (frame: string): void => {
    let event = 'message';
    const data: string[] = [];
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
    }
    if (!data.length) return;
    if (!['status', 'presentation', 'reset', 'done', 'error'].includes(event)) return;
    onEvent({ event, data: JSON.parse(data.join('\n')) });
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, '\n');
      if (buffer.length > 1_000_000) throw new Error('The response exceeded the streaming limit.');
      let boundary: number;
      while ((boundary = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, boundary); buffer = buffer.slice(boundary + 2);
        dispatch(frame);
      }
      if (done) break;
    }
    if (buffer.trim() && !buffer.trim().startsWith(':')) throw new Error('The response was interrupted. Please retry.');
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
