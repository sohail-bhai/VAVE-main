import React, { useState } from 'react';
import { Alert, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { LinearGradient } from 'expo-linear-gradient';

import { SpringPressable } from '../src/components/SpringPressable';
import { haptics } from '../src/services/haptics';
import { jarvisService } from '../src/services/jarvis';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

interface AwayOption {
  id: string;
  label: string;
  prompt: string;
  icon: string;
  enabled: boolean;
}

export default function WhileAwayScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const [options, setOptions] = useState<AwayOption[]>([
    {
      id: 'opt-1',
      label: 'Continue active project',
      prompt: 'Check status of my active project and summarize any blockers',
      icon: 'code-slash-outline',
      enabled: true,
    },
    {
      id: 'opt-2',
      label: 'Summarize important emails',
      prompt: 'Check my unread emails and summarize anything urgent',
      icon: 'mail-outline',
      enabled: true,
    },
    {
      id: 'opt-3',
      label: 'Check today calendar agenda',
      prompt: 'Summarize my upcoming calendar schedule for today',
      icon: 'calendar-outline',
      enabled: false,
    },
    {
      id: 'opt-4',
      label: 'Run PC health & disk report',
      prompt: 'Check disk space and background services health on my PC',
      icon: 'pulse-outline',
      enabled: false,
    },
  ]);
  const [busy, setBusy] = useState(false);

  const toggleOption = (id: string) => {
    haptics.selection();
    setOptions(prev => prev.map(opt => (opt.id === id ? { ...opt, enabled: !opt.enabled } : opt)));
  };

  const handleStartWorking = async () => {
    const chosen = options.filter(o => o.enabled);
    if (chosen.length === 0) {
      Alert.alert('Select Tasks', 'Enable at least one check for ALINA to start.');
      return;
    }
    setBusy(true);
    try {
      const combined = chosen.map(c => c.prompt).join('; ');
      const task = await jarvisService.processCommand(combined);
      haptics.success();
      router.replace(`/task/${task.id}`);
    } catch (error) {
      haptics.error();
      Alert.alert('Could not start', error instanceof Error ? error.message : 'Your PC did not answer.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <SpringPressable style={styles.backButton} onPress={() => router.back()} hitSlop={8}>
          <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
        </SpringPressable>
        <Ionicons name="airplane-outline" size={22} color={colors.primary} />
      </View>

      <ScrollView style={styles.container} contentContainerStyle={styles.content}>
        <Animated.View entering={FadeInDown.springify()} style={styles.titleSection}>
          <Text style={[styles.title, { color: colors.textPrimary }]}>While I'm Away</Text>
          <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
            Queue background checks on your PC and follow real-time progress from your phone.
          </Text>
        </Animated.View>

        <Animated.View
          entering={FadeInDown.delay(55).springify()}
          style={[styles.optionsCard, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          {options.map((opt, idx) => (
            <React.Fragment key={opt.id}>
              {idx > 0 && <View style={[styles.divider, { backgroundColor: colors.divider }]} />}
              <View style={styles.optionRow}>
                <View style={[styles.iconBox, { backgroundColor: colors.surface }]}>
                  <Ionicons name={opt.icon as any} size={20} color={colors.primary} />
                </View>
                <Text style={[styles.optionLabel, { color: colors.textPrimary }]}>{opt.label}</Text>
                <Switch
                  value={opt.enabled}
                  onValueChange={() => toggleOption(opt.id)}
                  trackColor={{ false: colors.border, true: colors.primaryLight }}
                  thumbColor={opt.enabled ? colors.primary : colors.textTertiary}
                />
              </View>
            </React.Fragment>
          ))}
        </Animated.View>

        <SpringPressable haptic="medium" disabled={busy} onPress={handleStartWorking}>
          <LinearGradient
            colors={['#E5892D', '#B86A1E']}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={styles.primaryButton}
          >
            <Ionicons name="play" size={18} color="#FFFFFF" />
            <Text style={styles.primaryButtonText}>{busy ? 'Starting...' : 'Run Selected Checks'}</Text>
          </LinearGradient>
        </SpringPressable>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
  },
  backButton: { width: 40, height: 40, justifyContent: 'center', alignItems: 'center' },
  container: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.xl },
  titleSection: { gap: spacing.xs },
  title: { ...typography.titleLarge },
  subtitle: { ...typography.body },
  optionsCard: { borderRadius: borderRadius.xl, padding: spacing.md, borderWidth: 1 },
  optionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: spacing.md,
    paddingHorizontal: spacing.sm,
    gap: spacing.md,
  },
  iconBox: { width: 38, height: 38, borderRadius: borderRadius.md, justifyContent: 'center', alignItems: 'center' },
  optionLabel: { ...typography.bodyMedium, flex: 1 },
  divider: { height: 1 },
  primaryButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 54,
    borderRadius: borderRadius.xl,
    gap: spacing.sm,
  },
  primaryButtonText: { ...typography.button, color: '#FFFFFF' },
});
