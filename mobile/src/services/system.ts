import { request, requestDataUri, requestUpload } from '../api/client';

export interface AppWatchItem {
  id: string;
  target: string;
  matched_title: string;
  note: string;
  status: 'watching' | 'completed' | 'cancelled' | 'missing' | 'failed';
  busy: boolean;
  busy_reason: string;
  polls: number;
  summary: string;
  created_at: number;
  finished_at: number | null;
}

export interface SystemOverview {
  hostname: string;
  uptime_seconds: number | null;
  cpu_percent: number | null;
  memory: {
    used_gb: number;
    available_gb: number;
    total_gb: number;
    percent: number;
  } | null;
  battery: {
    percent: number;
    plugged: boolean;
  } | null;
  disk: {
    drive: string;
    free_gb: number;
    total_gb: number;
  } | null;
  stopped: boolean;
  focus: {
    active: boolean;
    minutes?: number;
    remaining_seconds?: number;
    reason?: string;
    until?: number;
  };
  ollama: {
    online: boolean;
    models: string[];
    loaded_models: string[];
    tiers?: { simple: string; standard: string; complex: string };
  };
  tailscale: {
    installed: boolean;
    connected: boolean;
    ip: string;
    dns_name: string;
    peers_online?: number;
    relay_only_peers?: number;
    relays?: string[];
  };
  google?: {
    state: string;
    revoked?: boolean;
    reason?: string;
    detail: string;
  };
  telegram?: { configured: boolean };
  integrations?: { home_assistant?: boolean; telegram?: boolean; google?: boolean };
  addresses: string[];
}

export interface RemoteInputPayload {
  action: 'click' | 'double_click' | 'right_click' | 'drag' | 'scroll' | 'key' | 'type';
  x_ratio?: number;
  y_ratio?: number;
  end_x_ratio?: number;
  end_y_ratio?: number;
  clicks?: number;
  key?: string;
  text?: string;
}

export interface RemoteClipboardState {
  ok: boolean;
  text: string;
  redacted: boolean;
  reason?: string;
}

export interface VoiceTranscriptResult {
  ok: boolean;
  text: string;
  engine: string;
}

export interface RemoteInputResult {
  ok: boolean;
  action: string;
  detail: string;
  x?: number;
  y?: number;
  key?: string;
  dry_run?: boolean;
}

export const systemService = {
  async getOverview(forceRefresh = false): Promise<SystemOverview> {
    return request<SystemOverview>(`/api/system/overview${forceRefresh ? '?refresh=1' : ''}`);
  },

  async captureScreenDataUri(): Promise<string> {
    return requestDataUri('/api/system/screenshot?format=jpeg&max_width=1280&quality=78');
  },

  async toggleFocus(active?: boolean, minutes = 25, reason = ''): Promise<SystemOverview['focus']> {
    return request<SystemOverview['focus']>('/api/system/focus', {
      method: 'POST',
      body: {
        active: active === undefined ? null : active,
        minutes,
        reason,
      },
    });
  },

  async getFrequentCommands(limit = 6): Promise<string[]> {
    const res = await request<{ commands: Array<string | { pattern?: string; command?: string; goal?: string }> }>(
      `/api/commands/frequent?limit=${limit}`,
    );
    return (res.commands || [])
      .map(item => (typeof item === 'string' ? item : (item.pattern || item.command || item.goal || '')))
      .filter(Boolean);
  },

  async getShortcuts(): Promise<Array<{ trigger: string; expansion: string }>> {
    const res = await request<{ shortcuts: Array<{ trigger: string; expansion: string }> }>('/api/commands/shortcuts');
    return res.shortcuts || [];
  },

  async saveShortcut(trigger: string, expansion: string): Promise<void> {
    await request('/api/commands/shortcuts', {
      method: 'POST',
      body: { trigger, expansion },
    });
  },

  async getWatchers(): Promise<AppWatchItem[]> {
    const res = await request<{ watchers: AppWatchItem[] }>('/api/system/watchers');
    return res.watchers || [];
  },

  async startWatcher(target: string, note = ''): Promise<AppWatchItem> {
    return request<AppWatchItem>('/api/system/watchers', {
      method: 'POST',
      body: { target, note },
    });
  },

  async cancelWatcher(watchId: string): Promise<AppWatchItem> {
    return request<AppWatchItem>(`/api/system/watchers/${encodeURIComponent(watchId)}`, {
      method: 'DELETE',
    });
  },

  async sendTestNotification(): Promise<{ sent: boolean; id: string; message: string }> {
    return request<{ sent: boolean; id: string; message: string }>('/api/system/notify-test', {
      method: 'POST',
    });
  },

  async sendRemoteInput(payload: RemoteInputPayload): Promise<RemoteInputResult> {
    return request<RemoteInputResult>('/api/system/remote-input', {
      method: 'POST',
      body: payload,
    });
  },

  async getPcClipboard(): Promise<RemoteClipboardState> {
    return request<RemoteClipboardState>('/api/system/clipboard');
  },

  async setPcClipboard(text: string, paste = false): Promise<{ ok: boolean; pasted: boolean; detail: string }> {
    return request<{ ok: boolean; pasted: boolean; detail: string }>('/api/system/clipboard', {
      method: 'POST',
      body: { text, paste },
    });
  },

  async transcribeVoice(
    fileUri: string,
    filename = 'voice.m4a',
    mimeType = 'audio/mp4',
  ): Promise<VoiceTranscriptResult> {
    return requestUpload<VoiceTranscriptResult>('/api/system/voice', fileUri, filename, mimeType);
  },
};
