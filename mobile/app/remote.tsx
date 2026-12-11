import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Image,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import Animated, { FadeIn, FadeInDown, FadeInUp } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { LinearGradient } from 'expo-linear-gradient';
import { ProgressBar } from '../src/components/ProgressBar';
import { SpringPressable } from '../src/components/SpringPressable';
import { StatusBadge } from '../src/components/StatusBadge';
import { haptics } from '../src/services/haptics';
import { securityService } from '../src/services/security';
import { SystemOverview, systemService } from '../src/services/system';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

export default function RemoteControlScreen() {
  const router = useRouter();
  const { colors } = useTheme();

  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [screenUri, setScreenUri] = useState<string | null>(null);
  const [screenCapturedAt, setScreenCapturedAt] = useState('');
  const [capturing, setCapturing] = useState(false);
  const [liveWatch, setLiveWatch] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [busyFocus, setBusyFocus] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const captureInFlightRef = useRef(false);

  const loadOverview = useCallback(async (forceRefresh = false) => {
    try {
      const data = await systemService.getOverview(forceRefresh);
      setOverview(data);
      setErrorMsg('');
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : 'PC did not respond.');
    }
  }, []);

  useEffect(() => {
    loadOverview();
    const timer = setInterval(() => loadOverview(), 12000);
    return () => clearInterval(timer);
  }, [loadOverview]);

  const onRefresh = async () => {
    setRefreshing(true);
    await loadOverview(true);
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
    if (!liveWatch) return;
    handleCaptureScreen(true);
    const timer = setInterval(() => handleCaptureScreen(true), 3000);
    return () => clearInterval(timer);
  }, [liveWatch, handleCaptureScreen]);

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
                        {screenUri ? 'Refresh' : 'View Screen'}
                      </Text>
                    </>
                  )}
                </LinearGradient>
              </SpringPressable>
            </View>
          </View>

          {screenUri ? (
            <SpringPressable
              onPress={() => setFullscreen(true)}
              scaleTo={0.985}
              style={[styles.screenFrame, { borderColor: colors.border }]}
            >
              <Image source={{ uri: screenUri }} style={styles.screenImg} resizeMode="contain" />
              <View style={[styles.zoomHint, { backgroundColor: colors.overlay }]}>
                <Ionicons name="expand-outline" size={14} color="#FFFFFF" />
                <Text style={styles.zoomHintText}>Tap to expand</Text>
              </View>
            </SpringPressable>
          ) : (
            <View style={[styles.screenPlaceholder, { backgroundColor: colors.surface, borderColor: colors.border }]}>
              <Ionicons name="desktop-outline" size={34} color={colors.textTertiary} />
              <Text style={[styles.placeholderText, { color: colors.textSecondary }]}>
                Tap View Screen to inspect your laptop display from anywhere.
              </Text>
            </View>
          )}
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
              <Text style={[styles.tacticalLabel, { color: colors.success }]}>Resume VAVE</Text>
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
              label={overview?.tailscale?.connected ? 'Tailscale On' : 'LAN'}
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
              <SpringPressable onPress={() => setFullscreen(false)} style={styles.closeModalBtn}>
                <Ionicons name="close" size={24} color="#FFFFFF" />
              </SpringPressable>
            </View>
            {screenUri ? (
              <Image source={{ uri: screenUri }} style={styles.fullImg} resizeMode="contain" />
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
    height: 220,
    position: 'relative',
  },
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
  fullImg: { flex: 1, width: '100%' },
});
