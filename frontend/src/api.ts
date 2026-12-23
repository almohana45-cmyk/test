export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch("/api" + path, {
    method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    const d = data?.detail;
    throw new ApiError(r.status, Array.isArray(d) ? d.map((x) => `${x.field}: ${x.message}`).join("; ") : String(d ?? r.status));
  }
  return data as T;
}

/** Reconnecting live feed. Every reconnect starts with a full snapshot, so nothing missed offline is assumed. */
export function connect(onMessage: (type: string, data: any) => void, onState: (up: boolean) => void): () => void {
  let ws: WebSocket | null = null, timer = 0, delay = 1000, stopped = false;
  const open = () => {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    ws.onopen = () => { delay = 1000; onState(true); };
    ws.onmessage = (e) => { const m = JSON.parse(e.data); onMessage(m.type, m.data); };
    ws.onclose = () => {
      onState(false);
      if (!stopped) { timer = window.setTimeout(open, delay); delay = Math.min(delay * 2, 15000); }
    };
  };
  open();
  return () => { stopped = true; clearTimeout(timer); ws?.close(); };
}
