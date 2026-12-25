import React, { useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown, LinearTransition } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';

import { SpringPressable } from '../src/components/SpringPressable';
import { approvalsService } from '../src/services/approvals';
import { haptics } from '../src/services/haptics';
import { ApprovalRequest } from '../src/services/types';
import { useAppState } from '../src/store/AppContext';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

export default function ApprovalsScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const { dispatch } = useAppState();
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    loadApprovals();
  }, []);

  const loadApprovals = async () => {
    try {
      const data = await approvalsService.getAllApprovals();
      setApprovals(data);
      dispatch({
        type: 'SET_APPROVAL_COUNT',
        payload: data.filter(item => item.status === 'pending').length,
      });
    } catch (error) {
      Alert.alert(
        'Could not reach ALINA',
        error instanceof Error ? error.message : 'Your PC did not answer.',
      );
    }
  };

  const pendingApprovals = approvals.filter(a => a.status === 'pending');

  const handleApprove = async (id: string, title: string) => {
    setLoading(true);
    try {
      await approvalsService.approve(id);
      haptics.success();
      await loadApprovals();
      Alert.alert('Approved', `ALINA is continuing with "${title}".`);
    } catch (error) {
      haptics.error();
      Alert.alert('Could not approve', error instanceof Error ? error.message : 'Try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleDeny = async (id: string) => {
    setLoading(true);
    try {
      await approvalsService.deny(id);
      haptics.warning();
      await loadApprovals();
    } catch (error) {
      haptics.error();
      Alert.alert('Could not decline', error instanceof Error ? error.message : 'Try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <SpringPressable style={styles.backButton} onPress={() => router.back()} hitSlop={8}>
          <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
        </SpringPressable>
        <Text style={[styles.headerTitle, { color: colors.textPrimary }]}>Approvals</Text>
      </View>

      <ScrollView style={styles.container} contentContainerStyle={styles.content}>
        {pendingApprovals.length === 0 ? (
          <Animated.View
            entering={FadeInDown.springify()}
            style={[styles.emptyCard, { backgroundColor: colors.card, borderColor: colors.border }]}
          >
            <Ionicons name="shield-checkmark" size={48} color={colors.success} />
            <Text style={[styles.emptyTitle, { color: colors.textPrimary }]}>All Approvals Cleared</Text>
            <Text style={[styles.emptySub, { color: colors.textSecondary }]}>
              Consequential PC actions wait here for your permission first.
            </Text>
          </Animated.View>
        ) : (
          pendingApprovals.map((approval, index) => (
            <Animated.View
              key={approval.id}
              entering={FadeInDown.delay(index * 45).springify()}
              layout={LinearTransition.springify()}
              style={[styles.approvalCard, { backgroundColor: colors.card, borderColor: colors.border }]}
            >
              <View style={[styles.iconCircle, { backgroundColor: colors.primaryLight }]}>
                <Ionicons name="shield-outline" size={26} color={colors.primary} />
              </View>

              <Text style={[styles.title, { color: colors.textPrimary }]}>
                {approval.title || 'ALINA needs your approval'}
              </Text>
              <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
                {approval.description}
              </Text>

              {Object.keys(approval.metadata).length > 0 && (
                <View style={[styles.metadataBox, { backgroundColor: colors.surface }]}>
                  {Object.entries(approval.metadata).map(([k, v]) => (
                    <View key={k} style={styles.metaRow}>
                      <Text style={[styles.metaLabel, { color: colors.textSecondary }]}>{k}</Text>
                      <Text style={[styles.metaValue, { color: colors.textPrimary }]}>{String(v)}</Text>
                    </View>
                  ))}
                </View>
              )}

              <View style={styles.actionButtons}>
                <SpringPressable
                  style={[styles.notNowButton, { backgroundColor: colors.surface, borderColor: colors.border }]}
                  onPress={() => handleDeny(approval.id)}
                  disabled={loading}
                >
                  <Text style={[styles.notNowText, { color: colors.textSecondary }]}>Deny</Text>
                </SpringPressable>

                <SpringPressable
                  haptic="medium"
                  style={[styles.approveButton, { backgroundColor: colors.success }]}
                  onPress={() => handleApprove(approval.id, approval.title)}
                  disabled={loading}
                >
                  <Text style={styles.approveText}>Approve</Text>
                </SpringPressable>
              </View>
            </Animated.View>
          ))
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    gap: spacing.md,
  },
  backButton: { width: 40, height: 40, justifyContent: 'center', alignItems: 'center' },
  headerTitle: { ...typography.title },
  container: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.base },
  emptyCard: {
    borderRadius: borderRadius.xl,
    padding: spacing['2xl'],
    alignItems: 'center',
    gap: spacing.md,
    marginTop: spacing['2xl'],
    borderWidth: 1,
  },
  emptyTitle: { ...typography.subtitle },
  emptySub: { ...typography.caption, textAlign: 'center' },
  approvalCard: {
    borderRadius: borderRadius.xl,
    padding: spacing.lg,
    borderWidth: 1,
    alignItems: 'center',
  },
  iconCircle: {
    width: 52,
    height: 52,
    borderRadius: 26,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.md,
  },
  title: { ...typography.title, textAlign: 'center' },
  subtitle: { ...typography.body, textAlign: 'center', marginTop: spacing.xs, marginBottom: spacing.lg },
  metadataBox: {
    width: '100%',
    borderRadius: borderRadius.lg,
    padding: spacing.base,
    gap: spacing.sm,
    marginBottom: spacing.lg,
  },
  metaRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md },
  metaLabel: { ...typography.caption },
  metaValue: { ...typography.label, flexShrink: 1, textAlign: 'right' },
  actionButtons: { flexDirection: 'row', gap: spacing.md, width: '100%' },
  notNowButton: {
    flex: 1,
    minHeight: 48,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  approveButton: {
    flex: 1,
    minHeight: 48,
    borderRadius: borderRadius.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  notNowText: { ...typography.button },
  approveText: { ...typography.button, color: '#FFFFFF' },
});
