import {getRuntimeConfig} from '../api/client';

export type IncomingEnvelope =
  | {type: 'a2ui'; messages: unknown[]}
  | {type: 'catalog'; catalogId: string}
  | {type: 'chat_reply'; text: string}
  | {type: 'chat_delta'; chatId: string; delta: string}
  | {type: 'chat_done'; chatId: string; text: string; error?: boolean}
  | {type: 'chat_history'; messages: Array<{role: 'user' | 'bot' | 'error'; text: string; chatId?: string; ts?: number}>}
  | {type: 'error'; message: string}
  | {type: 'pong'; ts: number}
  | {type: 'monitor_state'; enabled: boolean}
  | {type: 'project_info'; name: string; flows: string[]}
  | {type: 'toast'; text: string}
  | {type: 'params_changed'; nodeId: string};

type Listener = (env: IncomingEnvelope) => void;

class WsBridge {
  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private queue: string[] = [];
  private reconnectTimer: number | undefined;
  private connectingPromise: Promise<void> | null = null;
  public urlOverride: string | null = null;
  public onStatusChange: ((connected: boolean) => void) | null = null;

  public async resolveUrl(): Promise<string> {
    if (this.urlOverride) return this.urlOverride;
    const envUrl = (import.meta.env.VITE_WS_URL as string | undefined) || '';
    if (envUrl.trim()) return envUrl.trim();
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    if (import.meta.env.DEV) {
      // In Vite dev server, /ws is proxied to the backend WebSocket port.
      return `${proto}://${window.location.host}/ws`;
    }
    const cfg = await getRuntimeConfig();
    return `${proto}://${window.location.hostname}:${cfg.wsPort || 8765}`;
  }

  public url = '';

  connect(): Promise<void> {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return this.connectingPromise || Promise.resolve();
    }
    if (this.connectingPromise) return this.connectingPromise;

    this.connectingPromise = this.resolveUrl()
      .catch(() => `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://127.0.0.1:8765`)
      .then((url) => this.openSocket(url))
      .finally(() => {
        this.connectingPromise = null;
      });
    return this.connectingPromise;
  }

  private openSocket(url: string) {
    this.url = url;
    const ws = new WebSocket(url);
    this.ws = ws;
    ws.onopen = () => {
      this.onStatusChange?.(true);
      const pending = this.queue.splice(0);
      for (const msg of pending) {
        ws.send(msg);
      }
    };
    ws.onmessage = (ev) => {
      try {
        const env = JSON.parse(ev.data as string) as IncomingEnvelope;
        for (const fn of this.listeners) {
          fn(env);
        }
      } catch (e) {
        console.error('Invalid WS message', e);
      }
    };
    ws.onclose = () => {
      this.onStatusChange?.(false);
      this.scheduleReconnect();
    };
    ws.onerror = () => {
      ws.close();
    };
  }

  private scheduleReconnect() {
    if (this.reconnectTimer !== undefined) return;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = undefined;
      this.connect();
    }, 2000);
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  sendCmd(cmd: Record<string, unknown>) {
    const raw = JSON.stringify(cmd);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(raw);
    } else {
      this.queue.push(raw);
    }
  }
}

export const wsBridge = new WsBridge();
