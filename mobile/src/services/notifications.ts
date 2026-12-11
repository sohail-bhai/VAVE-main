import * as Notifications from 'expo-notifications';
import { AppState, AppStateStatus, Platform } from 'react-native';

import { getHost, getToken, request, socketUrl } from '../api/client';
import { readValue, writeValue } from '../api/storage';

export const ALERT_CHANNEL_ID = 'vave-alerts';

const SEEN_IDS_KEY = 'vave.seen_notification_ids';
const MAX_STORED_SEEN_IDS = 80;
const FALLBACK_POLL_MS = 15000;
const FIRST_RETRY_MS = 1500;
const MAX_RETRY_MS = 15000;
const BACKLOG_GRACE_SECONDS = 60;

export interface ServerNotification {
  id: string;
  type: string;
  urgency: string;
  message: string;
  task_id?: string | null;
  agent_id?: string | null;
  capability?: string | null;
  risk?: string | null;
  approval_id?: string | null;
  needs_answer?: boolean;
  read?: boolean;
  timestamp: number;
}

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: true,
  }),
});

function routeForNotification(item: ServerNotification): string {
  if (item.type === 'app_watch_finished') return '/remote';
  if (item.type === 'approval_requested' || item.approval_id) return '/approvals';
  if (item.task_id) return `/task/${item.task_id}`;
  return '/(tabs)/activity';
}

function titleForNotification(item: ServerNotification): string {
  switch (item.type) {
    case 'app_watch_finished':
      return 'PC App Finished';
    case 'approval_requested':
      return 'Approval Needed on PC';
    case 'task_finished':
      return 'VAVE Task Completed';
    case 'task_failed':
      return 'VAVE Task Attention Needed';
    case 'helper_finished':
      return 'Helper Agent Finished';
    case 'helper_stalled':
      return 'Helper Needs Attention';
    case 'security_violation':
    case 'device_revoked':
      return 'VAVE Security Alert';
    default:
      return item.urgency === 'problem' ? 'VAVE Alert' : 'VAVE Update';
  }
}

export async function ensureNotificationChannel(): Promise<void> {
  if (Platform.OS !== 'android') return;
  await Notifications.setNotificationChannelAsync(ALERT_CHANNEL_ID, {
    name: 'VAVE Alerts',
    description: 'Notifications when watched PC apps, tasks, or approvals finish',
    importance: Notifications.AndroidImportance.HIGH,
    sound: 'default',
    vibrationPattern: [0, 220, 120, 220],
    lightColor: '#B86A1E',
    showBadge: true,
  });
}

export async function hasNotificationPermission(): Promise<boolean> {
  try {
    const settings = await Notifications.getPermissionsAsync();
    return Boolean(settings.granted);
  } catch {
    return false;
  }
}

export async function initNotifications(): Promise<boolean> {
  try {
    await ensureNotificationChannel();
    const existing = await Notifications.getPermissionsAsync();
    if (existing.granted) return true;
    const requested = await Notifications.requestPermissionsAsync();
    return Boolean(requested.granted);
  } catch {
    return false;
  }
}

export async function presentLocalNotification(item: ServerNotification): Promise<void> {
  try {
    await ensureNotificationChannel();
    await Notifications.scheduleNotificationAsync({
      content: {
        title: titleForNotification(item),
        body: item.message || 'Check your PC status in VAVE.',
        sound: 'default',
        data: {
          notificationId: item.id,
          type: item.type,
          route: routeForNotification(item),
          taskId: item.task_id ?? '',
        },
      },
      trigger: Platform.OS === 'android' ? { channelId: ALERT_CHANNEL_ID } : null,
    });
  } catch {
    // Ignore presentation failures if OS permission is denied.
  }
}

export interface NotificationBridgeOptions {
  onNotification: (item: ServerNotification) => void;
  onStatus?: (connected: boolean) => void;
}

/**
 * Keeps a single live notification bridge open to /ws/notifications with
 * persistent ID deduplication and a lightweight unread REST fallback poll.
 */
export function startNotificationBridge(options: NotificationBridgeOptions): () => void {
  let closed = false;
  let socket: WebSocket | null = null;
  let retryMs = FIRST_RETRY_MS;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let socketConnected = false;
  let loadSeenPromise: Promise<void> | null = null;
  const seenIds = new Set<string>();
  const startedAtSec = Math.floor(Date.now() / 1000) - BACKLOG_GRACE_SECONDS;

  const ensureSeenLoaded = (): Promise<void> => {
    if (!loadSeenPromise) {
      loadSeenPromise = (async () => {
        try {
          const raw = await readValue(SEEN_IDS_KEY);
          if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) {
              for (const id of parsed) {
                if (typeof id === 'string') seenIds.add(id);
              }
            }
          }
        } catch {
          // Corrupt cache should never block live alerts.
        }
      })();
    }
    return loadSeenPromise;
  };

  const rememberSeen = async (id: string) => {
    const trimmed = Array.from(seenIds).slice(-MAX_STORED_SEEN_IDS);
    try {
      await writeValue(SEEN_IDS_KEY, JSON.stringify(trimmed));
    } catch {
      // Storage errors are non-fatal for in-memory deduplication.
    }
    if (!trimmed.includes(id)) seenIds.add(id);
  };

  const handleIncoming = async (raw: unknown) => {
    if (!raw || typeof raw !== 'object') return;
    const item = raw as Partial<ServerNotification>;
    if (!item.id || !item.message || !item.type || item.type === 'ping') return;
    await ensureSeenLoaded();
    if (seenIds.has(item.id)) return;

    // Synchronously claim the ID before awaiting storage so concurrent WS + poll frames cannot double-fire.
    seenIds.add(item.id);
    const ts = typeof item.timestamp === 'number' ? item.timestamp : 0;
    const isOldBacklog = ts > 0 && ts < startedAtSec;
    await rememberSeen(item.id);
    if (isOldBacklog || item.read) return;

    options.onNotification(item as ServerNotification);
  };

  const pollUnread = async () => {
    if (closed || !getToken() || !getHost()) return;
    try {
      const res = await request<{ notifications: ServerNotification[] }>(
        '/api/notifications?unread_only=true&limit=10',
      );
      const items = [...(res.notifications || [])].reverse();
      for (const item of items) {
        await handleIncoming(item);
      }
    } catch {
      // Offline / unreachable host — silently wait for next attempt.
    }
  };

  const scheduleReconnect = () => {
    if (closed || retryTimer) return;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      connectSocket();
    }, retryMs);
    retryMs = Math.min(retryMs * 2, MAX_RETRY_MS);
  };

  const connectSocket = () => {
    if (closed || !getToken() || !getHost()) {
      options.onStatus?.(false);
      return;
    }
    if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    try {
      socket = new WebSocket(socketUrl('/ws/notifications'));
    } catch {
      options.onStatus?.(false);
      scheduleReconnect();
      return;
    }

    socket.onopen = () => {
      socketConnected = true;
      retryMs = FIRST_RETRY_MS;
      options.onStatus?.(true);
    };

    socket.onmessage = event => {
      try {
        const parsed = JSON.parse(String(event.data));
        void handleIncoming(parsed);
      } catch {
        // Ignore malformed frame.
      }
    };

    socket.onerror = () => {
      socketConnected = false;
      options.onStatus?.(false);
    };

    socket.onclose = () => {
      socketConnected = false;
      socket = null;
      options.onStatus?.(false);
      scheduleReconnect();
    };
  };

  const appStateSub = AppState.addEventListener('change', (nextState: AppStateStatus) => {
    if (nextState === 'active' && !closed) {
      connectSocket();
      void pollUnread();
    }
  });

  void ensureSeenLoaded().then(() => {
    if (closed) return;
    connectSocket();
    void pollUnread();
  });

  pollTimer = setInterval(() => {
    if (!getToken() || !getHost()) return;
    if (!socketConnected) {
      connectSocket();
      void pollUnread();
    }
  }, FALLBACK_POLL_MS);

  return () => {
    closed = true;
    appStateSub.remove();
    if (retryTimer) clearTimeout(retryTimer);
    if (pollTimer) clearInterval(pollTimer);
    if (socket) {
      socket.onclose = null;
      socket.close();
      socket = null;
    }
  };
}

export function subscribeNotificationResponses(
  onNavigate: (route: string) => void,
): () => void {
  const sub = Notifications.addNotificationResponseReceivedListener(response => {
    const data = response.notification.request.content.data as Record<string, unknown> | undefined;
    const route = typeof data?.route === 'string' ? data.route : '';
    if (route) {
      onNavigate(route);
    }
  });
  return () => sub.remove();
}
