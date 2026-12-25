import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown, FadeInUp } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useRouter } from 'expo-router';
import { LinearGradient } from 'expo-linear-gradient';

import { getHost } from '../../src/api/client';
import { openEventStream } from '../../src/api/live';
import { ApprovalSheet } from '../../src/components/ApprovalSheet';
import { JarvisInput } from '../../src/components/JarvisInput';
import { ProgressBar } from '../../src/components/ProgressBar';
import { QuickAction } from '../../src/components/QuickAction';
import { SpringPressable } from '../../src/components/SpringPressable';
import { OrbMode, VaveOrb } from '../../src/components/VaveOrb';
import { approvalsService } from '../../src/services/approvals';
import { haptics } from '../../src/services/haptics';
import { jarvisService } from '../../src/services/jarvis';
import { SystemOverview, systemService } from '../../src/services/system';
import { tasksService } from '../../src/services/tasks';
import { ApprovalRequest, Task } from '../../src/services/types';
import { useGoogleStatus } from '../../src/services/useGoogleStatus';
import { useAppState } from '../../src/store/AppContext';
import { borderRadius, spacing, typography, useTheme } from '../../src/theme';

export default function HomeScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const { state, dispatch } = useAppState();
  const [activeTask, setActiveTask] = useState<Task | null>(null);
  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [approvalVisible, setApprovalVisible] = useState(false);
  const [currentApproval, setCurrentApproval] = useState<ApprovalRequest | null>(null);
  const [online, setOnline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [problem, setProblem] = useState('');
  const google = useGoogleStatus();

  const greeting = jarvisService.getGreeting();
  const suggestions = [
    { label: 'View PC screen', icon: 'scan-outline' },
    { label: 'Focus 25m', icon: 'moon-outline' },
    ...jarvisService.getSuggestions(),
  ];

  const loadData = useCallback(async (forceRefresh = false) => {
    try {
      const [tasks, approvals, hostInfo] = await Promise.all([
        tasksService.getTasks(),
        approvalsService.getPendingApprovals(),
        systemService.getOverview(forceRefresh).catch(() => null),
      ]);

      dispatch({ type: 'SET_TASKS', payload: tasks });
      const active = tasks.find(task =>
        ['running', 'pending', 'waiting_approval'].includes(task.status),
      );
      setActiveTask(active ? ((await tasksService.getTask(active.id)) ?? active) : null);

      dispatch({ type: 'SET_APPROVAL_COUNT', payload: approvals.length });
      if (approvals.length > 0 && !currentApproval) {
        setCurrentApproval(approvals[0]);
      }

      if (hostInfo) {
        setOverview(hostInfo);
        dispatch({ type: 'SET_EMERGENCY_STOP', payload: hostInfo.stopped });
      }

      setOnline(true);
      setProblem('');
    } catch (error) {
      setOnline(false);
      setProblem(error instanceof Error ? error.message : 'Could not reach your PC.');
    }
  }, [dispatch]);

  const reloadTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');

  useEffect(() => {
    const sub = AppState.addEventListener('change', nextState => {
      setAppActive(nextState === 'active');
    });
    return () => sub.remove();
  }, []);

  useFocusEffect(
    useCallback(() => {
      if (!appActive) return;
      loadData();
      const scheduleReload = () => {
        if (reloadTimerRef.current) clearTimeout(reloadTimerRef.current);
        reloadTimerRef.current = setTimeout(() => {
          reloadTimerRef.current = null;
          loadData();
        }, 350);
      };
      const close = openEventStream({
        types: [
          'task_created', 'task_completed', 'task_failed', 'task_cancelled',
          'step_started', 'step_finished', 'approval_requested', 'approval_resolved',
          'emergency_stop', 'resume', 'app_watch_started', 'app_watch_finished',
        ],
        onEvent: scheduleReload,
        onStatus: setOnline,
      });
      const interval = setInterval(() => loadData(), 90000);
      return () => {
        close();
        clearInterval(interval);
        if (reloadTimerRef.current) clearTimeout(reloadTimerRef.current);
      };
    }, [appActive, loadData]),
  );

  const onRefresh = async () => {
    setRefreshing(true);
    await loadData(true);
    setRefreshing(false);
  };

  const handleCommand = useCallback(async (text: string) => {
    try {
      const task = await jarvisService.processCommand(text);
      setActiveTask(task);
      dispatch({ type: 'ADD_TASK', payload: task });
      haptics.success();
      setProblem('');
      router.push(`/task/${task.id}`);
    } catch (error) {
      haptics.error();
      setProblem(error instanceof Error ? error.message : 'ALINA could not start that.');
    }
  }, [dispatch, router]);

  const handleQuickAction = useCallback(async (label: string) => {
    if (label === 'View PC screen') {
      router.push('/remote');
      return;
    }
    if (label === 'Focus 25m') {
      try {
        await systemService.toggleFocus(undefined, 25);
        haptics.medium();
        loadData();
      } catch {
        router.push('/remote');
      }
      return;
    }
    switch (label) {
      case 'Continue my project':
        handleCommand('Continue my project on my laptop');
        break;
      case 'Find my files':
        router.push('/(tabs)/files');
        break;
      case 'Check my emails':
        handleCommand('Check my recent emails and summarize what matters');
        break;
      case 'Research something':
        handleCommand('Research the latest updates and summarize clearly');
        break;
      default:
        handleCommand(label);
    }
  }, [handleCommand, loadData, router]);

  const handleApprove = async () => {
    if (!currentApproval) return;
    await approvalsService.approve(currentApproval.id);
    setApprovalVisible(false);
    setCurrentApproval(null);
    loadData();
  };

  const handleDeny = async () => {
    if (!currentApproval) return;
    await approvalsService.deny(currentApproval.id);
    setApprovalVisible(false);
    setCurrentApproval(null);
    loadData();
  };

  const orbMode: OrbMode = !online
    ? 'offline'
    : overview?.stopped || state.isEmergencyStopped
    ? 'stopped'
    : state.approvalCount > 0
    ? 'approval'
    : activeTask && ['running', 'pending'].includes(activeTask.status)
    ? 'working'
    : 'idle';

  const orbStatus = (() => {
    if (orbMode === 'offline') return 'PC Offline · Tap to connect';
    if (orbMode === 'stopped') return 'Emergency Stop Active';
    if (orbMode === 'approval') return `${state.approvalCount} approval waiting · Tap`;
    if (orbMode === 'working') return activeTask?.title || 'Working on PC...';
    if (overview?.focus?.active) {
      const mins = Math.max(1, Math.ceil((overview.focus.remaining_seconds ?? 0) / 60));
      return `Focus Mode · ${mins}m left`;
    }
    return overview?.hostname ? `${overview.hostname} · Connected` : 'Connected to PC';
  })();

  const envCards = [
    {
      title: overview?.hostname || 'PC Host',
      status: online
        ? overview?.battery
          ? `${overview.battery.percent}% · Online`
          : 'Online'
        : 'Unreachable',
      color: online ? colors.primary : colors.textTertiary,
      bg: online ? colors.primaryLight : colors.surface,
      icon: 'laptop-outline',
      onPress: () => router.push('/remote'),
    },
    {
      title: 'PC Vitals',
      status: overview?.memory
        ? `RAM ${overview.memory.percent}% · CPU ${overview.cpu_percent ?? 0}%`
        : 'Live telemetry',
      color: colors.success,
      bg: colors.successLight,
      icon: 'hardware-chip-outline',
      onPress: () => router.push('/remote'),
    },
    {
      title: 'Google',
      status: google.loading
        ? 'Checking'
        : google.revoked
          ? 'Reconnect'
          : google.connected
            ? 'Connected'
            : 'Sign in',
      color: google.revoked
        ? colors.error
        : google.connected
          ? colors.warning
          : colors.textSecondary,
      bg: google.revoked
        ? colors.errorLight
        : google.connected
          ? colors.warningLight
          : colors.surface,
      icon: 'logo-google',
      onPress: () => router.push('/google' as any),
    },
    {
      title: 'Tailscale / Web',
      status: overview?.tailscale?.connected
        ? overview.tailscale.ip
        : online
        ? 'LAN ready'
        : 'Waiting',
      color: colors.info,
      bg: colors.infoLight,
      icon: 'globe-outline',
      onPress: () => router.push('/remote'),
    },
  ];

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <ScrollView
        style={styles.container}
        contentContainerStyle={styles.content}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />
        }
      >
        {/* Top Header */}
        <Animated.View entering={FadeInDown.duration(320)} style={styles.topBar}>
          <SpringPressable
            onPress={() => router.push('/remote')}
            style={[styles.hostChip, { backgroundColor: colors.card, borderColor: colors.border }]}
          >
            <View
              style={[
                styles.liveDot,
                { backgroundColor: online ? colors.success : colors.error },
              ]}
            />
            <Text style={[styles.hostChipText, { color: colors.textPrimary }]}>
              {overview?.tailscale?.connected ? 'Tailscale' : online ? 'LAN' : 'Offline'}
            </Text>
            <Ionicons name="chevron-forward" size={14} color={colors.textTertiary} />
          </SpringPressable>

          <View style={styles.topBarRight}>
            <SpringPressable
              onPress={() => router.push('/approvals')}
              style={[styles.iconBtn, { backgroundColor: colors.card, borderColor: colors.border }]}
            >
              <Ionicons name="shield-checkmark-outline" size={20} color={colors.textPrimary} />
              {state.approvalCount > 0 && (
                <View style={[styles.notificationDot, { backgroundColor: colors.notificationBadge }]} />
              )}
            </SpringPressable>

            <SpringPressable onPress={() => router.push('/(tabs)/you')}>
              <LinearGradient
                colors={['#E5892D', '#B86A1E']}
                start={{ x: 0, y: 0 }}
                end={{ x: 1, y: 1 }}
                style={styles.avatarSmall}
              >
                <Text style={styles.avatarSmallText}>{state.user.initials}</Text>
              </LinearGradient>
            </SpringPressable>
          </View>
        </Animated.View>

        {/* Hero Living Orb */}
        <Animated.View entering={FadeInDown.delay(45).springify().damping(18)} style={styles.orbSection}>
          <VaveOrb
            mode={orbMode}
            size={112}
            statusLabel={orbStatus}
            onPress={() => {
              if (!online) router.push('/connect');
              else if (state.approvalCount > 0) router.push('/approvals');
              else router.push('/remote');
            }}
          />
          <Text style={[styles.greetingSub, { color: colors.textSecondary }]}>{greeting}</Text>
          <Text style={[styles.greetingTitle, { color: colors.textPrimary }]}>
            Your PC, in your pocket
          </Text>
        </Animated.View>

        {/* Command Input Bar */}
        <Animated.View entering={FadeInDown.delay(95).springify().damping(18)} style={styles.inputSection}>
          <JarvisInput onSubmit={handleCommand} />

          {problem ? (
            <SpringPressable
              style={[styles.problemBar, { backgroundColor: colors.errorLight }]}
              onPress={() => router.push('/connect')}
            >
              <Ionicons name="cloud-offline-outline" size={16} color={colors.error} />
              <Text style={[styles.problemText, { color: colors.error }]}>
                {problem} Tap to pair or update {getHost() || 'host'}.
              </Text>
            </SpringPressable>
          ) : null}
        </Animated.View>

        {/* Suggestion Chips */}
        <Animated.View entering={FadeInDown.delay(130).springify().damping(18)}>
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.quickActionsScroll}
          >
            {suggestions.map((s) => (
              <QuickAction
                key={s.label}
                label={s.label}
                icon={s.icon}
                onPress={() => handleQuickAction(s.label)}
              />
            ))}
          </ScrollView>
        </Animated.View>

        {/* Current Active Task Card */}
        {activeTask && ['running', 'pending', 'waiting_approval'].includes(activeTask.status) && (
          <Animated.View
            entering={FadeInDown.delay(160).springify().damping(18)}
            style={styles.activeTaskSection}
          >
            <SpringPressable
              scaleTo={0.98}
              style={[
                styles.currentTaskCard,
                { backgroundColor: colors.cardElevated, borderColor: colors.primary },
              ]}
              onPress={() => router.push(`/task/${activeTask.id}`)}
            >
              <View style={styles.taskCardHeader}>
                <View style={styles.taskCardTag}>
                  <Ionicons name="pulse" size={14} color={colors.primary} />
                  <Text style={[styles.taskTagText, { color: colors.primary }]}>Active Task</Text>
                </View>
                <Text style={[styles.viewDetailsText, { color: colors.textSecondary }]}>
                  Inspect ›
                </Text>
              </View>
              <Text style={[styles.taskCardTitle, { color: colors.textPrimary }]} numberOfLines={1}>
                {activeTask.title}
              </Text>
              <Text style={[styles.taskCardSub, { color: colors.textSecondary }]} numberOfLines={2}>
                {activeTask.description}
              </Text>
              <ProgressBar progress={activeTask.progress} showLabel />
            </SpringPressable>
          </Animated.View>
        )}

        {/* Environment & Live Telemetry Grid */}
        <Animated.View entering={FadeInUp.delay(180).springify().damping(18)} style={styles.envGrid}>
          {envCards.map((env) => (
            <SpringPressable
              key={env.title}
              scaleTo={0.96}
              onPress={env.onPress}
              style={[
                styles.envCard,
                { backgroundColor: colors.card, borderColor: colors.border },
              ]}
            >
              <View style={[styles.envIconWrap, { backgroundColor: env.bg }]}>
                <Ionicons name={env.icon as any} size={18} color={env.color} />
              </View>
              <Text style={[styles.envTitle, { color: colors.textPrimary }]} numberOfLines={1}>
                {env.title}
              </Text>
              <Text
                style={[styles.envStatus, { color: env.color }, typography.tabular]}
                numberOfLines={1}
              >
                {env.status}
              </Text>
            </SpringPressable>
          ))}
        </Animated.View>

        {/* Feature Spotlight Row */}
        <Animated.View entering={FadeInUp.delay(220).springify().damping(18)} style={styles.shortcutsRow}>
          <SpringPressable
            onPress={() => router.push('/remote')}
            style={[styles.spotlightCard, { backgroundColor: colors.card, borderColor: colors.border }]}
          >
            <Ionicons name="desktop-outline" size={20} color={colors.primary} />
            <Text style={[styles.spotlightTitle, { color: colors.textPrimary }]}>PC Screen ›</Text>
            <Text style={[styles.spotlightSub, { color: colors.textSecondary }]}>
              Snapshot, RAM, Focus & Kill
            </Text>
          </SpringPressable>

          <SpringPressable
            onPress={() => router.push('/(tabs)/files')}
            style={[styles.spotlightCard, { backgroundColor: colors.card, borderColor: colors.border }]}
          >
            <Ionicons name="folder-open-outline" size={20} color={colors.info} />
            <Text style={[styles.spotlightTitle, { color: colors.textPrimary }]}>PC Files ›</Text>
            <Text style={[styles.spotlightSub, { color: colors.textSecondary }]}>
              Download & upload over Wi-Fi
            </Text>
          </SpringPressable>
        </Animated.View>
      </ScrollView>

      <ApprovalSheet
        approval={currentApproval}
        visible={approvalVisible}
        onApprove={handleApprove}
        onDeny={handleDeny}
        onClose={() => setApprovalVisible(false)}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  container: { flex: 1 },
  content: { paddingBottom: spacing['2xl'] },
  topBar: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
  },
  hostChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    minHeight: 38,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  liveDot: { width: 8, height: 8, borderRadius: 4 },
  hostChipText: { ...typography.captionMedium },
  topBarRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  iconBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    position: 'relative',
  },
  notificationDot: {
    position: 'absolute',
    top: 7,
    right: 7,
    width: 8,
    height: 8,
    borderRadius: 4,
  },
  avatarSmall: {
    width: 40,
    height: 40,
    borderRadius: 20,
    justifyContent: 'center',
    alignItems: 'center',
  },
  avatarSmallText: { fontSize: 15, fontWeight: '700', color: '#FFFFFF' },
  orbSection: {
    alignItems: 'center',
    paddingTop: spacing.sm,
    paddingBottom: spacing.md,
    paddingHorizontal: spacing.lg,
  },
  greetingSub: { ...typography.captionMedium, marginTop: spacing.md },
  greetingTitle: { ...typography.titleLarge, marginTop: 2, textAlign: 'center' },
  inputSection: { paddingHorizontal: spacing.lg, paddingBottom: spacing.md },
  problemBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderRadius: borderRadius.md,
    paddingHorizontal: spacing.base,
    paddingVertical: spacing.md,
    marginTop: spacing.md,
  },
  problemText: { ...typography.caption, flex: 1 },
  quickActionsScroll: { paddingHorizontal: spacing.lg, gap: spacing.sm },
  activeTaskSection: { paddingHorizontal: spacing.lg, paddingTop: spacing.lg },
  currentTaskCard: {
    borderRadius: borderRadius.xl,
    padding: spacing.base,
    borderWidth: 1.5,
  },
  taskCardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: spacing.xs,
  },
  taskCardTag: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  taskTagText: { ...typography.captionMedium },
  viewDetailsText: { ...typography.captionMedium },
  taskCardTitle: { ...typography.subtitle },
  taskCardSub: { ...typography.caption, marginTop: 2, marginBottom: spacing.md },
  envGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.lg,
    gap: spacing.sm,
  },
  envCard: {
    width: '48.5%',
    borderRadius: borderRadius.xl,
    padding: spacing.md,
    gap: 5,
    borderWidth: 1,
  },
  envIconWrap: {
    width: 34,
    height: 34,
    borderRadius: 10,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  envTitle: { ...typography.bodyMedium, fontSize: 14.5 },
  envStatus: { ...typography.captionMedium },
  shortcutsRow: {
    flexDirection: 'row',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    gap: spacing.sm,
  },
  spotlightCard: {
    flex: 1,
    borderRadius: borderRadius.xl,
    padding: spacing.md,
    borderWidth: 1,
    gap: 3,
  },
  spotlightTitle: { ...typography.bodyMedium, fontSize: 14.5, marginTop: 4 },
  spotlightSub: { ...typography.caption },
});
