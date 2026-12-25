import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  AppState,
  GestureResponderEvent,
  Image,
  LayoutChangeEvent,
  Linking,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import Animated, { FadeIn, FadeInDown, FadeInUp } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import * as Clipboard from 'expo-clipboard';
import { useFocusEffect, useRouter } from 'expo-router';
import { LinearGradient } from 'expo-linear-gradient';
import { ProgressBar } from '../src/components/ProgressBar';
import { SpringPressable } from '../src/components/SpringPressable';
import { StatusBadge } from '../src/components/StatusBadge';
import { haptics } from '../src/services/haptics';
import {
  hasNotificationPermission,
  initNotifications,
  syncActiveWatchStickyNotification,
} from '../src/services/notifications';
import { securityService } from '../src/services/security';
import { AppWatchItem, SystemOverview, systemService } from '../src/services/system';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

type PointerAction = 'click' | 'double_click' | 'right_click' | 'drag';

const QUICK_KEYS: Array<{ label: string; key: string }> = [
  { label: 'Enter', key: 'enter' },
  { label: 'Esc', key: 'esc' },
  { label: 'Ctrl+V', key: 'ctrl+v' },
  { label: 'Ctrl+C', key: 'ctrl+c' },
  { label: 'Alt+Tab', key: 'alt+tab' },
  { label: 'Space', key: 'space' },
  { label: 'Bksp', key: 'backspace' },
];

export default function RemoteControlScreen() {
  const router = useRouter();
  const { colors } = useTheme();

  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [screenUri, setScreenUri] = useState<string | null>(null);
  const [screenCapturedAt, setScreenCapturedAt] = useState('');
  const [screenAspect, setScreenAspect] = useState(16 / 9);
  const [capturing, setCapturing] = useState(false);
  const [liveWatch, setLiveWatch] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [tapControlEnabled, setTapControlEnabled] = useState(false);
  const [pointerMode, setPointerMode] = useState<PointerAction>('click');
  const [dragAnchor, setDragAnchor] = useState<{ xRatio: number; yRatio: number } | null>(null);
  const [tapMarker, setTapMarker] = useState<{ xRatio: number; yRatio: number } | null>(null);
  const [remoteTypeInput, setRemoteTypeInput] = useState('');
  const [sendingInput, setSendingInput] = useState(false);
  const [clipboardSyncing, setClipboardSyncing] = useState(false);
  const [busyFocus, setBusyFocus] = useState(false);
  const [watchers, setWatchers] = useState<AppWatchItem[]>([]);
  const [watchTargetInput, setWatchTargetInput] = useState('');
  const [busyWatchTarget, setBusyWatchTarget] = useState<string | null>(null);
  const [busyTestAlert, setBusyTestAlert] = useState(false);
  const [alertsGranted, setAlertsGranted] = useState(true);
  const [focused, setFocused] = useState(true);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  const [errorMsg, setErrorMsg] = useState('');
  const captureInFlightRef = useRef(false);
  const inlineSizeRef = useRef({ width: 0, height: 0 });
  const modalSizeRef = useRef({ width: 0, height: 0 });
  const tapMarkerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadOverview = useCallback(async (forceRefresh = false) => {
    try {
      const data = await systemService.getOverview(forceRefresh);
      setOverview(data);
      setErrorMsg('');
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : 'PC did not respond.');
    }
  }, []);

  const loadWatchers = useCallback(async () => {
    try {
      const items = await systemService.getWatchers();
      setWatchers(items);
    } catch {
      // Non-fatal if endpoint temporarily busy.
    }
  }, []);

  useEffect(() => {
    const sub = AppState.addEventListener('change', nextState => {
      setAppActive(nextState === 'active');
    });
    return () => {
      sub.remove();
      if (tapMarkerTimerRef.current) clearTimeout(tapMarkerTimerRef.current);
    };
  }, []);

  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      if (!appActive) {
        return () => setFocused(false);
      }
      loadOverview();
      loadWatchers();
      hasNotificationPermission().then(setAlertsGranted);
      const timer = setInterval(() => loadOverview(), 30000);
      return () => {
        setFocused(false);
        clearInterval(timer);
      };
    }, [appActive, loadOverview, loadWatchers]),
  );

  const hasActiveWatch = watchers.some(item => item.status === 'watching');

  useEffect(() => {
    void syncActiveWatchStickyNotification(watchers);
  }, [watchers]);

  useEffect(() => {
    if (!focused || !appActive) return;
    const pollMs = hasActiveWatch ? 6000 : 25000;
    const timer = setInterval(() => loadWatchers(), pollMs);
    return () => clearInterval(timer);
  }, [focused, appActive, hasActiveWatch, loadWatchers]);

  const onRefresh = async () => {
    setRefreshing(true);
    await Promise.all([loadOverview(true), loadWatchers()]);
    setRefreshing(false);
  };

  const handleCaptureScreen = useCallback(async (silent = false) => {
    if (captureInFlightRef.current) return;
    captureInFlightRef.current = true;
    if (!silent) setCapturing(true);
    if (!silent) setErrorMsg('');
    try {
      const uri = await systemService.captureScreenDataUri();
      setScreenUri(uri);
      setScreenCapturedAt(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }));
      if (!silent) haptics.success();
    } catch (error) {
      if (!silent) haptics.error();
      setErrorMsg(error instanceof Error ? error.message : 'Screen capture failed.');
    } finally {
      captureInFlightRef.current = false;
      if (!silent) setCapturing(false);
    }
  }, []);

  useEffect(() => {
    if (!liveWatch || !focused || !appActive) return;
    handleCaptureScreen(true);
    const timer = setInterval(() => handleCaptureScreen(true), 3000);
    return () => clearInterval(timer);
  }, [liveWatch, focused, appActive, handleCaptureScreen]);

  const triggerRemoteRefresh = useCallback(() => {
    setTimeout(() => {
      void handleCaptureScreen(true);
    }, 360);
  }, [handleCaptureScreen]);

  const handleScreenTap = async (
    event: GestureResponderEvent,
    size: { width: number; height: number },
  ) => {
    if (!tapControlEnabled) {
      if (!fullscreen) setFullscreen(true);
      return;
    }
    if (!size.width || !size.height || sendingInput) return;
    const { locationX, locationY } = event.nativeEvent;
    const xRatio = Math.max(0, Math.min(1, locationX / size.width));
    const yRatio = Math.max(0, Math.min(1, locationY / size.height));

    if (pointerMode === 'drag') {
      if (!dragAnchor) {
        setDragAnchor({ xRatio, yRatio });
        haptics.selection();
        return;
      }
      const start = dragAnchor;
      setDragAnchor(null);
      setTapMarker({ xRatio, yRatio });
      if (tapMarkerTimerRef.current) clearTimeout(tapMarkerTimerRef.current);
      tapMarkerTimerRef.current = setTimeout(() => setTapMarker(null), 950);
      setSendingInput(true);
      try {
        haptics.medium();
        await systemService.sendRemoteInput({
          action: 'drag',
          x_ratio: start.xRatio,
          y_ratio: start.yRatio,
          end_x_ratio: xRatio,
          end_y_ratio: yRatio,
        });
        setErrorMsg('');
        triggerRemoteRefresh();
      } catch (error) {
        haptics.error();
        setErrorMsg(error instanceof Error ? error.message : 'Remote drag failed.');
      } finally {
        setSendingInput(false);
      }
      return;
    }

    setTapMarker({ xRatio, yRatio });
    if (tapMarkerTimerRef.current) clearTimeout(tapMarkerTimerRef.current);
    tapMarkerTimerRef.current = setTimeout(() => setTapMarker(null), 950);

    setSendingInput(true);
    try {
      haptics.medium();
      await systemService.sendRemoteInput({
        action: pointerMode,
        x_ratio: xRatio,
        y_ratio: yRatio,
      });
      setErrorMsg('');
      triggerRemoteRefresh();
    } catch (error) {
      haptics.error();
      setErrorMsg(error instanceof Error ? error.message : 'Remote click failed.');
    } finally {
      setSendingInput(false);
    }
  };

  const handleScroll = async (clicks: number) => {
    if (sendingInput) return;
    setSendingInput(true);
    try {
      haptics.light();
      await systemService.sendRemoteInput({ action: 'scroll', clicks });
      setErrorMsg('');
      if (screenUri) triggerRemoteRefresh();
    } catch (error) {
      haptics.error();
      setErrorMsg(error instanceof Error ? error.message : 'PC scroll failed.');
    } finally {
      setSendingInput(false);
    }
  };

  const handleCopyPcToPhone = async () => {
    if (clipboardSyncing) return;
    setClipboardSyncing(true);
    try {
      const res = await systemService.getPcClipboard();
      if (res.redacted) {
        Alert.alert('Sensitive Clipboard Withheld', res.reason || 'Secret detected in PC clipboard.');
        return;
      }
      if (!res.text) {
        Alert.alert('PC Clipboard Empty', 'Nothing is currently copied on your PC.');
        return;
      }
      await Clipboard.setStringAsync(res.text);
      haptics.success();
      Alert.alert('Copied to Phone', `${res.text.length} character(s) copied from your PC.`);
    } catch (error) {
      haptics.error();
      Alert.alert('Clipboard Sync Failed', error instanceof Error ? error.message : 'Try again.');
    } finally {
      setClipboardSyncing(false);
    }
  };

  const handleSendPhoneToPc = async (pasteImmediately: boolean) => {
    if (clipboardSyncing) return;
    setClipboardSyncing(true);
    try {
      const phoneText = await Clipboard.getStringAsync();
      if (!phoneText || !phoneText.trim()) {
        Alert.alert('Phone Clipboard Empty', 'Copy some text on your phone first.');
        return;
      }
      await systemService.setPcClipboard(phoneText, pasteImmediately);
      haptics.success();
      if (pasteImmediately && screenUri) triggerRemoteRefresh();
      Alert.alert(
        pasteImmediately ? 'Pasted on PC' : 'Copied to PC',
        `${phoneText.length} character(s) synced to your PC.`,
      );
    } catch (error) {
      haptics.error();
      Alert.alert('Clipboard Sync Failed', error instanceof Error ? error.message : 'Try again.');
    } finally {
      setClipboardSyncing(false);
    }
  };

  const handleQuickKey = async (key: string) => {
    if (sendingInput) return;
    setSendingInput(true);
    try {
      haptics.light();
      await systemService.sendRemoteInput({ action: 'key', key });
      setErrorMsg('');
      if (screenUri) triggerRemoteRefresh();
    } catch (error) {
      haptics.error();
      setErrorMsg(error instanceof Error ? error.message : `Key ${key} failed.`);
    } finally {
      setSendingInput(false);
    }
  };

  const handleSendText = async () => {
    const text = remoteTypeInput.trim();
    if (!text || sendingInput) return;
    setSendingInput(true);
    try {
      haptics.light();
      await systemService.sendRemoteInput({ action: 'type', text });
      setRemoteTypeInput('');
      setErrorMsg('');
      if (screenUri) triggerRemoteRefresh();
    } catch (error) {
      haptics.error();
      setErrorMsg(error instanceof Error ? error.message : 'Could not type on PC.');
    } finally {
      setSendingInput(false);
    }
  };

  const handleFocusToggle = async () => {
    setBusyFocus(true);
    try {
      await systemService.toggleFocus(undefined, 25);
      haptics.medium();
      await loadOverview();
    } catch (error) {
      haptics.error();
      Alert.alert('Focus Mode', error instanceof Error ? error.message : 'Could not change Focus Mode.');
    } finally {
      setBusyFocus(false);
    }
  };

  const handleEmergencyStop = () => {
    Alert.alert(
      'Emergency Stop PC Actions?',
      'All running tasks, helpers, and remote actions pause immediately until you resume.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Stop Everything',
          style: 'destructive',
          onPress: async () => {
            try {
              await securityService.emergencyStop();
              haptics.error();
              await loadOverview();
            } catch (error) {
              Alert.alert('Stop failed', error instanceof Error ? error.message : 'Try again.');
            }
          },
        },
      ],
    );
  };

  const handleResume = async () => {
    try {
      await securityService.resumeFromEmergency();
      haptics.success();
      await loadOverview();
    } catch (error) {
      Alert.alert('Resume failed', error instanceof Error ? error.message : 'Try again.');
    }
  };

  const shareAddress = async (url: string) => {
    haptics.light();
    await Share.share({ message: url }).catch(() => {});
  };

  const handleEnableAlerts = async () => {
    const granted = await initNotifications();
    setAlertsGranted(granted);
    if (!granted) {
      Alert.alert(
        'Enable Notifications',
        'Allow notifications for ALINA in Android App Info so you see alerts when watched PC apps finish.',
      );
    } else {
      haptics.success();
    }
  };

  const handleStartWatch = async (rawTarget: string, fromInput = false) => {
    const target = rawTarget.trim();
    if (!target || busyWatchTarget) return;
    setBusyWatchTarget(target);
    try {
      if (!alertsGranted) {
        const granted = await initNotifications();
        setAlertsGranted(granted);
      }
      const created = await systemService.startWatcher(target);
      setWatchers(prev => [created, ...prev.filter(item => item.id !== created.id)].slice(0, 8));
      if (fromInput) setWatchTargetInput('');
      haptics.success();
    } catch (error) {
      haptics.error();
      Alert.alert(
        'App Watch Failed',
        error instanceof Error ? error.message : `Could not watch "${target}" on your PC.`,
      );
    } finally {
      setBusyWatchTarget(null);
    }
  };

  const handleCancelWatch = async (watchId: string) => {
    try {
      const updated = await systemService.cancelWatcher(watchId);
      setWatchers(prev => prev.map(item => (item.id === watchId ? updated : item)));
      haptics.light();
    } catch (error) {
      Alert.alert('Cancel Watch', error instanceof Error ? error.message : 'Could not cancel watch.');
    }
  };

  const handleSendTestAlert = async () => {
    if (busyTestAlert) return;
    setBusyTestAlert(true);
    try {
      const granted = await initNotifications();
      setAlertsGranted(granted);
      await systemService.sendTestNotification();
      haptics.success();
      if (!granted) {
        Alert.alert(
          'Notification Permission Needed',
          'PC sent the test alert, but Android notification permission is turned off for ALINA.',
        );
      }
    } catch (error) {
      haptics.error();
      Alert.alert('Test Alert Failed', error instanceof Error ? error.message : 'PC did not respond.');
    } finally {
      setBusyTestAlert(false);
    }
  };

  const focusRemaining = overview?.focus?.active
    ? Math.max(1, Math.ceil((overview.focus.remaining_seconds ?? 0) / 60))
    : 0;

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <SpringPressable onPress={() => router.back()} style={styles.backBtn} hitSlop={10}>
          <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
        </SpringPressable>
        <View style={styles.headerCenter}>
          <Text style={[styles.headerTitle, { color: colors.textPrimary }]}>
            {overview?.hostname || 'PC Remote'}
          </Text>
          <Text style={[styles.headerSub, { color: colors.textSecondary }]}>
            Live Screen & Host Control
          </Text>
        </View>
        <StatusBadge
          label={overview?.stopped ? 'Stopped' : overview ? 'Online' : 'Connecting'}
          variant={overview?.stopped ? 'error' : overview ? 'success' : 'default'}
        />
      </View>

      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />
        }
      >
        {errorMsg ? (
          <Animated.View
            entering={FadeIn.duration(180)}
            style={[styles.errorCard, { backgroundColor: colors.errorLight, borderColor: colors.error }]}
          >
            <Ionicons name="alert-circle" size={18} color={colors.error} />
            <Text style={[styles.errorText, { color: colors.error }]}>{errorMsg}</Text>
          </Animated.View>
        ) : null}

        {/* Remote Screen Snapshot Card */}
        <Animated.View
          entering={FadeInDown.delay(40).springify().damping(18)}
          style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          <View style={styles.cardHeader}>
            <View style={styles.headerMeta}>
              <Text style={[styles.cardTitle, { color: colors.textPrimary }]}>Live PC Display</Text>
              <Text style={[styles.cardSub, { color: colors.textSecondary }, typography.tabular]}>
                {screenCapturedAt ? `Captured at ${screenCapturedAt}` : 'On-demand JPEG view'}
              </Text>
            </View>
            <View style={styles.screenActions}>
              <SpringPressable
                onPress={() => {
                  haptics.selection();
                  setTapControlEnabled(prev => !prev);
                }}
                style={[
                  styles.liveToggleBtn,
                  {
                    backgroundColor: tapControlEnabled ? colors.primaryLight : colors.surface,
                    borderColor: tapControlEnabled ? colors.primary : colors.border,
                  },
                ]}
              >
                <Ionicons
                  name={tapControlEnabled ? 'hand-left' : 'expand-outline'}
                  size={13}
                  color={tapControlEnabled ? colors.primaryDark : colors.textSecondary}
                />
                <Text
                  style={[
                    styles.liveToggleText,
                    { color: tapControlEnabled ? colors.primaryDark : colors.textSecondary },
                  ]}
                >
                  {tapControlEnabled ? 'Click On' : 'Zoom'}
                </Text>
              </SpringPressable>
              <SpringPressable
                onPress={() => {
                  haptics.selection();
                  setLiveWatch(prev => !prev);
                }}
                style={[
                  styles.liveToggleBtn,
                  {
                    backgroundColor: liveWatch ? colors.successLight : colors.surface,
                    borderColor: liveWatch ? colors.success : colors.border,
                  },
                ]}
              >
                <View
                  style={[
                    styles.liveToggleDot,
                    { backgroundColor: liveWatch ? colors.success : colors.textTertiary },
                  ]}
                />
                <Text
                  style={[
                    styles.liveToggleText,
                    { color: liveWatch ? colors.success : colors.textSecondary },
                  ]}
                >
                  {liveWatch ? 'Live 3s' : 'Auto'}
                </Text>
              </SpringPressable>
              <SpringPressable
                onPress={() => handleCaptureScreen(false)}
                disabled={capturing}
                haptic="medium"
                style={styles.captureBtnWrap}
              >
                <LinearGradient
                  colors={['#E5892D', '#B86A1E']}
                  start={{ x: 0, y: 0 }}
                  end={{ x: 1, y: 1 }}
                  style={styles.captureBtn}
                >
                  {capturing ? (
                    <ActivityIndicator size="small" color="#FFFFFF" />
                  ) : (
                    <>
                      <Ionicons name="scan-outline" size={16} color="#FFFFFF" />
                      <Text style={styles.captureBtnText}>
                        {screenUri ? 'Refresh' : 'View'}
                      </Text>
                    </>
                  )}
                </LinearGradient>
              </SpringPressable>
            </View>
          </View>

          {tapControlEnabled ? (
            <View style={styles.pointerModeRow}>
              {([
                { id: 'click', label: 'Click' },
                { id: 'double_click', label: '2x Click' },
                { id: 'right_click', label: 'Right Click' },
                { id: 'drag', label: dragAnchor ? 'Drag End' : 'Drag' },
              ] as const).map(opt => {
                const selected = pointerMode === opt.id;
                return (
                  <SpringPressable
                    key={opt.id}
                    onPress={() => {
                      haptics.selection();
                      setDragAnchor(null);
                      setPointerMode(opt.id);
                    }}
                    style={[
                      styles.pointerChip,
                      {
                        backgroundColor: selected ? colors.primaryLight : colors.surface,
                        borderColor: selected ? colors.primary : colors.border,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.pointerChipText,
                        { color: selected ? colors.primaryDark : colors.textSecondary },
                      ]}
                    >
                      {opt.label}
                    </Text>
                  </SpringPressable>
                );
              })}
            </View>
          ) : null}

          {screenUri ? (
            <Pressable
              onLayout={(e: LayoutChangeEvent) => {
                const { width, height } = e.nativeEvent.layout;
                inlineSizeRef.current = { width, height };
              }}
              onPress={e => void handleScreenTap(e, inlineSizeRef.current)}
              style={[
                styles.screenFrame,
                { borderColor: tapControlEnabled ? colors.primary : colors.border, aspectRatio: screenAspect },
              ]}
            >
              <Image
                source={{ uri: screenUri }}
                style={styles.screenImg}
                resizeMode="stretch"
                onLoad={e => {
                  const src = e.nativeEvent?.source;
                  if (src && src.width > 0 && src.height > 0) {
                    setScreenAspect(src.width / src.height);
                  }
                }}
              />
              {dragAnchor ? (
                <View
                  pointerEvents="none"
                  style={[
                    styles.tapReticle,
                    {
                      left: `${dragAnchor.xRatio * 100}%`,
                      top: `${dragAnchor.yRatio * 100}%`,
                      borderColor: colors.info,
                      backgroundColor: 'rgba(59, 130, 246, 0.28)',
                    },
                  ]}
                />
              ) : null}
              {tapMarker ? (
                <View
                  pointerEvents="none"
                  style={[
                    styles.tapReticle,
                    {
                      left: `${tapMarker.xRatio * 100}%`,
                      top: `${tapMarker.yRatio * 100}%`,
                      borderColor: colors.primary,
                      backgroundColor: 'rgba(229, 137, 45, 0.28)',
                    },
                  ]}
                />
              ) : null}
              <View style={[styles.zoomHint, { backgroundColor: colors.overlay }]}>
                <Ionicons name={tapControlEnabled ? 'locate-outline' : 'expand-outline'} size={14} color="#FFFFFF" />
                <Text style={styles.zoomHintText}>
                  {tapControlEnabled
                    ? pointerMode === 'drag'
                      ? dragAnchor
                        ? 'Tap destination to drop'
                        : 'Tap start point to drag'
                      : `Tap anywhere to ${pointerMode.replace('_', ' ')}`
                    : 'Tap to expand'}
                </Text>
              </View>
            </Pressable>
          ) : (
            <View style={[styles.screenPlaceholder, { backgroundColor: colors.surface, borderColor: colors.border }]}>
              <Ionicons name="desktop-outline" size={34} color={colors.textTertiary} />
              <Text style={[styles.placeholderText, { color: colors.textSecondary }]}>
                Tap View to inspect your laptop display from anywhere.
              </Text>
            </View>
          )}

          {/* Remote Keyboard & Scroll Strip */}
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.keyBarRow}
          >
            <SpringPressable
              onPress={() => void handleScroll(5)}
              disabled={sendingInput}
              style={[styles.keyPill, { backgroundColor: colors.surface, borderColor: colors.border }]}
            >
              <Text style={[styles.keyPillText, { color: colors.primaryDark }, typography.mono]}>▲ Scroll</Text>
            </SpringPressable>
            <SpringPressable
              onPress={() => void handleScroll(-5)}
              disabled={sendingInput}
              style={[styles.keyPill, { backgroundColor: colors.surface, borderColor: colors.border }]}
            >
              <Text style={[styles.keyPillText, { color: colors.primaryDark }, typography.mono]}>▼ Scroll</Text>
            </SpringPressable>
            {QUICK_KEYS.map(item => (
              <SpringPressable
                key={item.key}
                onPress={() => void handleQuickKey(item.key)}
                disabled={sendingInput}
                style={[styles.keyPill, { backgroundColor: colors.surface, borderColor: colors.border }]}
              >
                <Text style={[styles.keyPillText, { color: colors.textPrimary }, typography.mono]}>
                  {item.label}
                </Text>
              </SpringPressable>
            ))}
          </ScrollView>

          <View style={styles.customWatchRow}>
            <TextInput
              value={remoteTypeInput}
              onChangeText={setRemoteTypeInput}
              placeholder="Type text directly onto your PC..."
              placeholderTextColor={colors.textTertiary}
              returnKeyType="send"
              onSubmitEditing={() => void handleSendText()}
              style={[
                styles.watchInput,
                {
                  color: colors.textPrimary,
                  backgroundColor: colors.surface,
                  borderColor: colors.border,
                },
              ]}
            />
            <SpringPressable
              onPress={() => void handleSendText()}
              disabled={!remoteTypeInput.trim() || sendingInput}
              style={[
                styles.watchAddBtn,
                {
                  backgroundColor: remoteTypeInput.trim() ? colors.primary : colors.surface,
                  borderColor: remoteTypeInput.trim() ? colors.primary : colors.border,
                },
              ]}
            >
              <Text
                style={[
                  styles.watchAddText,
                  { color: remoteTypeInput.trim() ? '#FFFFFF' : colors.textTertiary },
                ]}
              >
                Type
              </Text>
            </SpringPressable>
          </View>

          {/* Phone <-> PC Clipboard Sync */}
          <View style={styles.clipboardSyncRow}>
            <SpringPressable
              onPress={() => void handleCopyPcToPhone()}
              disabled={clipboardSyncing}
              style={[styles.clipSyncBtn, { backgroundColor: colors.surface, borderColor: colors.border }]}
            >
              <Ionicons name="download-outline" size={14} color={colors.primaryDark} />
              <Text style={[styles.clipSyncText, { color: colors.textPrimary }]}>PC → Phone</Text>
            </SpringPressable>
            <SpringPressable
              onPress={() => void handleSendPhoneToPc(false)}
              disabled={clipboardSyncing}
              style={[styles.clipSyncBtn, { backgroundColor: colors.surface, borderColor: colors.border }]}
            >
              <Ionicons name="share-outline" size={14} color={colors.primaryDark} />
              <Text style={[styles.clipSyncText, { color: colors.textPrimary }]}>Phone → PC</Text>
            </SpringPressable>
            <SpringPressable
              onPress={() => void handleSendPhoneToPc(true)}
              disabled={clipboardSyncing}
              style={[styles.clipSyncBtn, { backgroundColor: colors.primaryLight, borderColor: colors.primary }]}
            >
              <Ionicons name="clipboard-outline" size={14} color={colors.primaryDark} />
              <Text style={[styles.clipSyncText, { color: colors.primaryDark }]}>Paste to PC</Text>
            </SpringPressable>
          </View>
        </Animated.View>

        {/* Tactical Safety & Focus Controls */}
        <Animated.View entering={FadeInDown.delay(90).springify().damping(18)} style={styles.tacticalRow}>
          <SpringPressable
            onPress={handleFocusToggle}
            disabled={busyFocus}
            haptic="medium"
            style={[
              styles.tacticalBtn,
              {
                backgroundColor: overview?.focus?.active ? colors.primaryLight : colors.card,
                borderColor: overview?.focus?.active ? colors.primary : colors.border,
              },
            ]}
          >
            <Ionicons
              name={overview?.focus?.active ? 'moon' : 'moon-outline'}
              size={22}
              color={overview?.focus?.active ? colors.primary : colors.textPrimary}
            />
            <Text style={[styles.tacticalLabel, { color: colors.textPrimary }]}>
              {overview?.focus?.active ? 'Focus Active' : 'Focus 25m'}
            </Text>
            <Text style={[styles.tacticalSub, { color: colors.textSecondary }, typography.tabular]}>
              {overview?.focus?.active ? `${focusRemaining}m left · Tap off` : 'Mute alerts'}
            </Text>
          </SpringPressable>

          {overview?.stopped ? (
            <SpringPressable
              onPress={handleResume}
              haptic="medium"
              style={[
                styles.tacticalBtn,
                { backgroundColor: colors.successLight, borderColor: colors.success },
              ]}
            >
              <Ionicons name="play-circle" size={22} color={colors.success} />
              <Text style={[styles.tacticalLabel, { color: colors.success }]}>Resume ALINA</Text>
              <Text style={[styles.tacticalSub, { color: colors.success }]}>Restore PC control</Text>
            </SpringPressable>
          ) : (
            <SpringPressable
              onPress={handleEmergencyStop}
              haptic="medium"
              style={[
                styles.tacticalBtn,
                { backgroundColor: colors.errorLight, borderColor: colors.error },
              ]}
            >
              <Ionicons name="hand-left" size={22} color={colors.error} />
              <Text style={[styles.tacticalLabel, { color: colors.error }]}>Emergency Stop</Text>
              <Text style={[styles.tacticalSub, { color: colors.error }]}>Halt PC actions</Text>
            </SpringPressable>
          )}
        </Animated.View>

        {/* PC App Completion Watchers */}
        <Animated.View
          entering={FadeInDown.delay(115).springify().damping(18)}
          style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          <View style={styles.cardHeader}>
            <View style={styles.headerMeta}>
              <Text style={[styles.cardTitle, { color: colors.textPrimary }]}>App Watch & Alerts</Text>
              <Text style={[styles.cardSub, { color: colors.textSecondary }]}>
                Ping this phone when ChatGPT or a PC app finishes
              </Text>
            </View>
            <View style={styles.watchHeaderActions}>
              {!alertsGranted ? (
                <SpringPressable
                  onPress={handleEnableAlerts}
                  style={[styles.smallPillBtn, { backgroundColor: colors.warningLight, borderColor: colors.warning }]}
                >
                  <Ionicons name="notifications-off-outline" size={14} color={colors.warning} />
                  <Text style={[styles.smallPillText, { color: colors.warning }]}>Allow</Text>
                </SpringPressable>
              ) : null}
              <SpringPressable
                onPress={handleSendTestAlert}
                disabled={busyTestAlert}
                style={[styles.smallPillBtn, { backgroundColor: colors.surface, borderColor: colors.border }]}
              >
                {busyTestAlert ? (
                  <ActivityIndicator size="small" color={colors.primary} />
                ) : (
                  <>
                    <Ionicons name="notifications-outline" size={14} color={colors.primary} />
                    <Text style={[styles.smallPillText, { color: colors.textPrimary }]}>Test Alert</Text>
                  </>
                )}
              </SpringPressable>
            </View>
          </View>

          <View style={styles.presetRow}>
            {['ChatGPT', 'Codex', 'PowerShell'].map(appName => {
              const activeForPreset = watchers.some(
                w => w.status === 'watching' && w.target.toLowerCase() === appName.toLowerCase(),
              );
              const isStarting = busyWatchTarget === appName;
              return (
                <SpringPressable
                  key={appName}
                  onPress={() => handleStartWatch(appName)}
                  disabled={Boolean(busyWatchTarget)}
                  haptic="light"
                  style={[
                    styles.presetChip,
                    {
                      backgroundColor: activeForPreset ? colors.primaryLight : colors.surface,
                      borderColor: activeForPreset ? colors.primary : colors.border,
                    },
                  ]}
                >
                  {isStarting ? (
                    <ActivityIndicator size="small" color={colors.primary} />
                  ) : (
                    <Ionicons
                      name={activeForPreset ? 'radio-button-on' : 'eye-outline'}
                      size={14}
                      color={activeForPreset ? colors.primaryDark : colors.primary}
                    />
                  )}
                  <Text
                    style={[
                      styles.presetChipText,
                      { color: activeForPreset ? colors.primaryDark : colors.textPrimary },
                    ]}
                  >
                    {activeForPreset ? `Watching ${appName}` : `Watch ${appName}`}
                  </Text>
                </SpringPressable>
              );
            })}
          </View>

          <View style={styles.customWatchRow}>
            <TextInput
              value={watchTargetInput}
              onChangeText={setWatchTargetInput}
              placeholder="Or any open window title (e.g. Brave, Claude)"
              placeholderTextColor={colors.textTertiary}
              returnKeyType="done"
              onSubmitEditing={() => handleStartWatch(watchTargetInput, true)}
              style={[
                styles.watchInput,
                {
                  color: colors.textPrimary,
                  backgroundColor: colors.surface,
                  borderColor: colors.border,
                },
              ]}
            />
            <SpringPressable
              onPress={() => handleStartWatch(watchTargetInput, true)}
              disabled={!watchTargetInput.trim() || Boolean(busyWatchTarget)}
              style={[
                styles.watchAddBtn,
                {
                  backgroundColor: watchTargetInput.trim() ? colors.primary : colors.surface,
                  borderColor: watchTargetInput.trim() ? colors.primary : colors.border,
                },
              ]}
            >
              <Text
                style={[
                  styles.watchAddText,
                  { color: watchTargetInput.trim() ? '#FFFFFF' : colors.textTertiary },
                ]}
              >
                Watch
              </Text>
            </SpringPressable>
          </View>

          {watchers.length > 0 ? (
            <View style={styles.watchList}>
              {watchers.slice(0, 4).map(item => {
                const variant =
                  item.status === 'completed'
                    ? 'success'
                    : item.status === 'watching'
                      ? 'warning'
                      : item.status === 'failed' || item.status === 'missing'
                        ? 'error'
                        : 'default';
                const statusLabel =
                  item.status === 'watching'
                    ? item.busy
                      ? 'Working'
                      : 'Watching'
                    : item.status === 'completed'
                      ? 'Done'
                      : item.status;
                return (
                  <View
                    key={item.id}
                    style={[
                      styles.watchItem,
                      { backgroundColor: colors.surface, borderColor: colors.border },
                    ]}
                  >
                    <View style={styles.watchItemMeta}>
                      <View style={styles.watchItemTop}>
                        <Text style={[styles.watchItemTitle, { color: colors.textPrimary }]} numberOfLines={1}>
                          {item.matched_title || item.target}
                        </Text>
                        <StatusBadge label={statusLabel} variant={variant} />
                      </View>
                      <Text style={[styles.watchItemSub, { color: colors.textSecondary }]} numberOfLines={2}>
                        {item.summary || item.busy_reason || 'Checking window output automatically'}
                      </Text>
                    </View>
                    {item.status === 'watching' ? (
                      <Pressable
                        onPress={() => handleCancelWatch(item.id)}
                        hitSlop={10}
                        style={styles.cancelWatchBtn}
                      >
                        <Ionicons name="close-circle-outline" size={20} color={colors.textSecondary} />
                      </Pressable>
                    ) : null}
                  </View>
                );
              })}
            </View>
          ) : null}

          <View style={[styles.dozeBanner, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            <Ionicons name="battery-charging-outline" size={16} color={colors.primary} />
            <Text style={[styles.dozeText, { color: colors.textSecondary }]}>
              {hasActiveWatch
                ? 'Live watch active — keep ALINA Battery set to Unrestricted for locked-screen alerts.'
                : 'Want reliable lock-screen alerts on 5G? Set Battery to Unrestricted in App Info.'}
            </Text>
            <SpringPressable
              onPress={() => void Linking.openSettings()}
              style={[styles.dozeBtn, { borderColor: colors.border }]}
            >
              <Text style={[styles.dozeBtnText, { color: colors.primaryDark }]}>Battery</Text>
            </SpringPressable>
          </View>
        </Animated.View>

        {/* PC Vitals Telemetry */}
        <Animated.View
          entering={FadeInDown.delay(140).springify().damping(18)}
          style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          <Text style={[styles.cardTitle, { color: colors.textPrimary, marginBottom: spacing.md }]}>
            System Vitals
          </Text>

          <View style={styles.vitalGroup}>
            <View style={styles.vitalRow}>
              <Text style={[styles.vitalLabel, { color: colors.textSecondary }]}>Memory</Text>
              <Text style={[styles.vitalValue, { color: colors.textPrimary }, typography.tabular]}>
                {overview?.memory
                  ? `${overview.memory.used_gb} / ${overview.memory.total_gb} GB`
                  : '—'}
              </Text>
            </View>
            <ProgressBar progress={overview?.memory?.percent ?? 0} height={8} />
          </View>

          <View style={styles.kvGrid}>
            <View style={[styles.kvBox, { backgroundColor: colors.surface }]}>
              <Text style={[styles.kvKey, { color: colors.textSecondary }]}>CPU</Text>
              <Text style={[styles.kvVal, { color: colors.textPrimary }, typography.tabular]}>
                {overview?.cpu_percent != null ? `${overview.cpu_percent}%` : '—'}
              </Text>
            </View>
            <View style={[styles.kvBox, { backgroundColor: colors.surface }]}>
              <Text style={[styles.kvKey, { color: colors.textSecondary }]}>Battery</Text>
              <Text style={[styles.kvVal, { color: colors.textPrimary }, typography.tabular]}>
                {overview?.battery
                  ? `${overview.battery.percent}%${overview.battery.plugged ? ' ⚡' : ''}`
                  : 'AC / N/A'}
              </Text>
            </View>
            <View style={[styles.kvBox, { backgroundColor: colors.surface }]}>
              <Text style={[styles.kvKey, { color: colors.textSecondary }]}>Disk Free</Text>
              <Text style={[styles.kvVal, { color: colors.textPrimary }, typography.tabular]}>
                {overview?.disk ? `${overview.disk.free_gb} GB (${overview.disk.drive})` : '—'}
              </Text>
            </View>
            <View style={[styles.kvBox, { backgroundColor: colors.surface }]}>
              <Text style={[styles.kvKey, { color: colors.textSecondary }]}>Local AI (Ollama)</Text>
              <Text style={[styles.kvVal, { color: overview?.ollama?.online ? colors.success : colors.textSecondary }]}>
                {overview?.ollama?.online
                  ? overview.ollama.loaded_models.length
                    ? `Warm: ${overview.ollama.loaded_models[0]}`
                    : `${overview.ollama.models.length} models`
                  : 'Offline'}
              </Text>
            </View>
            {overview?.google?.revoked ? (
              <SpringPressable
                onPress={() => router.push('/google' as any)}
                style={[styles.kvBox, { backgroundColor: colors.errorLight }]}
              >
                <Text style={[styles.kvKey, { color: colors.error }]}>Google Workspace</Text>
                <Text style={[styles.kvVal, { color: colors.error }]}>Reconnect required ›</Text>
              </SpringPressable>
            ) : null}
          </View>
        </Animated.View>

        {/* Tailscale & Remote Addresses */}
        <Animated.View
          entering={FadeInUp.delay(180).springify().damping(18)}
          style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          <View style={styles.cardHeader}>
            <View>
              <Text style={[styles.cardTitle, { color: colors.textPrimary }]}>Anywhere Reach</Text>
              <Text style={[styles.cardSub, { color: colors.textSecondary }]}>
                Tailscale mesh & Wi-Fi endpoints
              </Text>
            </View>
            <StatusBadge
              label={
                overview?.tailscale?.connected
                  ? overview.tailscale.relay_only_peers && overview.tailscale.relays?.length
                    ? `Relay · ${overview.tailscale.relays[0]}`
                    : overview.tailscale.peers_online
                      ? 'Tailscale Direct'
                      : 'Tailscale On'
                  : 'LAN'
              }
              variant={overview?.tailscale?.connected ? 'success' : 'info'}
            />
          </View>

          {overview?.tailscale?.ip ? (
            <SpringPressable
              onPress={() => shareAddress(`http://${overview.tailscale.ip}:8765/m`)}
              style={[styles.addrItem, { backgroundColor: colors.primaryLight, borderColor: colors.border }]}
            >
              <View style={styles.addrInfo}>
                <Text style={[styles.addrLabel, { color: colors.primaryDark }]}>Tailscale IP</Text>
                <Text style={[styles.addrVal, { color: colors.textPrimary }, typography.mono]}>
                  http://{overview.tailscale.ip}:8765
                </Text>
              </View>
              <Ionicons name="share-outline" size={18} color={colors.primaryDark} />
            </SpringPressable>
          ) : null}

          {(overview?.addresses || []).slice(0, 3).map((ip) => (
            <SpringPressable
              key={ip}
              onPress={() => shareAddress(`http://${ip}:8765/m`)}
              style={[styles.addrItem, { backgroundColor: colors.surface, borderColor: colors.border }]}
            >
              <Text style={[styles.addrVal, { color: colors.textPrimary }, typography.mono]}>
                http://{ip}:8765
              </Text>
              <Ionicons name="copy-outline" size={16} color={colors.textSecondary} />
            </SpringPressable>
          ))}
        </Animated.View>
      </ScrollView>

      {/* Fullscreen Screenshot Inspector */}
      <Modal visible={fullscreen} transparent animationType="fade" onRequestClose={() => setFullscreen(false)}>
        <View style={styles.modalBackdrop}>
          <SafeAreaView style={styles.modalSafe}>
            <View style={styles.modalTop}>
              <Text style={styles.modalTitle}>Live PC Display</Text>
              <View style={styles.screenActions}>
                <SpringPressable
                  onPress={() => {
                    haptics.selection();
                    setTapControlEnabled(prev => !prev);
                  }}
                  style={[
                    styles.liveToggleBtn,
                    {
                      backgroundColor: tapControlEnabled ? colors.primary : 'rgba(255,255,255,0.12)',
                      borderColor: tapControlEnabled ? colors.primary : 'rgba(255,255,255,0.28)',
                    },
                  ]}
                >
                  <Ionicons name={tapControlEnabled ? 'hand-left' : 'eye-outline'} size={14} color="#FFFFFF" />
                  <Text style={[styles.liveToggleText, { color: '#FFFFFF' }]}>
                    {tapControlEnabled ? 'Click On' : 'View Only'}
                  </Text>
                </SpringPressable>
                <SpringPressable onPress={() => setFullscreen(false)} style={styles.closeModalBtn}>
                  <Ionicons name="close" size={24} color="#FFFFFF" />
                </SpringPressable>
              </View>
            </View>
            {screenUri ? (
              <View style={styles.modalImgStage}>
                <Pressable
                  onLayout={(e: LayoutChangeEvent) => {
                    const { width, height } = e.nativeEvent.layout;
                    modalSizeRef.current = { width, height };
                  }}
                  onPress={e => {
                    if (tapControlEnabled) {
                      void handleScreenTap(e, modalSizeRef.current);
                    }
                  }}
                  style={[styles.modalImgBox, { aspectRatio: screenAspect }]}
                >
                  <Image source={{ uri: screenUri }} style={styles.fullImg} resizeMode="stretch" />
                  {dragAnchor ? (
                    <View
                      pointerEvents="none"
                      style={[
                        styles.tapReticle,
                        {
                          left: `${dragAnchor.xRatio * 100}%`,
                          top: `${dragAnchor.yRatio * 100}%`,
                          borderColor: colors.info,
                          backgroundColor: 'rgba(59, 130, 246, 0.28)',
                        },
                      ]}
                    />
                  ) : null}
                  {tapMarker ? (
                    <View
                      pointerEvents="none"
                      style={[
                        styles.tapReticle,
                        {
                          left: `${tapMarker.xRatio * 100}%`,
                          top: `${tapMarker.yRatio * 100}%`,
                          borderColor: colors.primary,
                          backgroundColor: 'rgba(229, 137, 45, 0.28)',
                        },
                      ]}
                    />
                  ) : null}
                </Pressable>
              </View>
            ) : null}
          </SafeAreaView>
        </View>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1 },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  backBtn: {
    width: 42,
    height: 42,
    borderRadius: 21,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerCenter: { flex: 1 },
  headerTitle: { ...typography.title },
  headerSub: { ...typography.caption },
  scroll: { flex: 1 },
  content: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing['4xl'],
    gap: spacing.md,
  },
  errorCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  errorText: { ...typography.captionMedium, flex: 1 },
  card: {
    borderRadius: borderRadius.xl,
    borderWidth: 1,
    padding: spacing.base,
  },
  cardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: spacing.md,
    gap: spacing.sm,
  },
  headerMeta: { flex: 1 },
  screenActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  liveToggleBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    minHeight: 40,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  liveToggleDot: {
    width: 7,
    height: 7,
    borderRadius: 4,
  },
  liveToggleText: { ...typography.captionMedium },
  cardTitle: { ...typography.subtitle },
  cardSub: { ...typography.caption, marginTop: 2 },
  captureBtnWrap: {},
  captureBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 14,
    minHeight: 40,
    borderRadius: borderRadius.full,
  },
  captureBtnText: { ...typography.label, color: '#FFFFFF' },
  screenFrame: {
    borderRadius: borderRadius.md,
    borderWidth: 1,
    overflow: 'hidden',
    backgroundColor: '#120E0B',
    width: '100%',
    position: 'relative',
  },
  pointerModeRow: {
    flexDirection: 'row',
    gap: spacing.xs,
    marginBottom: spacing.sm,
  },
  pointerChip: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  pointerChipText: { ...typography.captionMedium },
  tapReticle: {
    position: 'absolute',
    width: 24,
    height: 24,
    marginLeft: -12,
    marginTop: -12,
    borderRadius: 12,
    borderWidth: 2,
  },
  keyBarRow: {
    gap: spacing.xs,
    paddingVertical: spacing.sm,
  },
  keyPill: {
    paddingHorizontal: 11,
    paddingVertical: 6,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  keyPillText: { fontSize: 12 },
  dozeBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    marginTop: spacing.md,
    padding: spacing.sm,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  dozeText: { ...typography.caption, flex: 1 },
  dozeBtn: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  dozeBtnText: { ...typography.captionMedium },
  screenImg: { width: '100%', height: '100%' },
  zoomHint: {
    position: 'absolute',
    right: 8,
    bottom: 8,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 999,
  },
  zoomHintText: { color: '#FFFFFF', fontSize: 11, fontWeight: '600' },
  screenPlaceholder: {
    height: 148,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.xl,
    gap: spacing.sm,
  },
  placeholderText: { ...typography.caption, textAlign: 'center' },
  tacticalRow: {
    flexDirection: 'row',
    gap: spacing.md,
  },
  tacticalBtn: {
    flex: 1,
    borderRadius: borderRadius.xl,
    borderWidth: 1.5,
    padding: spacing.base,
    minHeight: 92,
    justifyContent: 'center',
    gap: 4,
  },
  tacticalLabel: { ...typography.bodyMedium, marginTop: 4 },
  tacticalSub: { ...typography.caption },
  watchHeaderActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  smallPillBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    minHeight: 34,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  smallPillText: { ...typography.captionMedium },
  presetRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
    marginBottom: spacing.sm,
  },
  presetChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    minHeight: 38,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  presetChipText: { ...typography.captionMedium },
  customWatchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  watchInput: {
    flex: 1,
    minHeight: 42,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    paddingHorizontal: spacing.md,
    ...typography.caption,
    fontSize: 13.5,
  },
  watchAddBtn: {
    minHeight: 42,
    paddingHorizontal: 16,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  watchAddText: { ...typography.label },
  watchList: {
    marginTop: spacing.md,
    gap: spacing.xs,
  },
  watchItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  watchItemMeta: { flex: 1, gap: 3 },
  watchItemTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.xs,
  },
  watchItemTitle: { ...typography.captionMedium, flex: 1 },
  watchItemSub: { ...typography.caption },
  cancelWatchBtn: {
    width: 34,
    height: 34,
    alignItems: 'center',
    justifyContent: 'center',
  },
  vitalGroup: { gap: spacing.xs, marginBottom: spacing.md },
  vitalRow: { flexDirection: 'row', justifyContent: 'space-between' },
  vitalLabel: { ...typography.captionMedium },
  vitalValue: { ...typography.captionMedium },
  kvGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  kvBox: {
    width: '48.5%',
    borderRadius: borderRadius.md,
    padding: spacing.md,
    gap: 3,
  },
  kvKey: { ...typography.caption },
  kvVal: { ...typography.bodyMedium, fontSize: 14.5 },
  addrItem: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    padding: spacing.md,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    marginTop: spacing.xs,
    minHeight: 46,
  },
  addrInfo: { flex: 1 },
  addrLabel: { ...typography.labelSmall, marginBottom: 2 },
  addrVal: { flex: 1 },
  modalBackdrop: { flex: 1, backgroundColor: '#090706' },
  modalSafe: { flex: 1 },
  modalTop: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
  },
  modalTitle: { ...typography.subtitle, color: '#FFFFFF' },
  closeModalBtn: {
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
  },
  fullImg: { width: '100%', height: '100%' },
  modalImgStage: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.sm,
  },
  modalImgBox: {
    width: '100%',
    maxHeight: '100%',
    position: 'relative',
    overflow: 'hidden',
  },
  clipboardSyncRow: {
    flexDirection: 'row',
    gap: spacing.xs,
    marginTop: spacing.sm,
  },
  clipSyncBtn: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 5,
    paddingVertical: 8,
    paddingHorizontal: 8,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  clipSyncText: { ...typography.captionMedium },
});
