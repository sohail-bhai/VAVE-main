import React, { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';
import { Ionicons } from '@expo/vector-icons';
import { ProgressBar } from './ProgressBar';
import { SpringPressable } from './SpringPressable';
import { StatusBadge } from './StatusBadge';
import { Task } from '../services/types';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface TaskCardProps {
  task: Task;
  compact?: boolean;
  onPress?: () => void;
}

export function TaskCard({ task, compact = false, onPress }: TaskCardProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const spin = useSharedValue(0);

  useEffect(() => {
    if (task.status === 'running' && !reduced) {
      spin.value = withRepeat(
        withTiming(360, { duration: 1800, easing: Easing.linear }),
        -1,
        false,
      );
    } else {
      cancelAnimation(spin);
      spin.value = 0;
    }
  }, [task.status, reduced]);

  const spinStyle = useAnimatedStyle(() => ({
    transform: [{ rotate: `${spin.value}deg` }],
  }));

  const iconSpec = (() => {
    switch (task.status) {
      case 'running':
        return { name: 'sync-circle', color: colors.primary };
      case 'completed':
        return { name: 'checkmark-circle', color: colors.success };
      case 'failed':
        return { name: 'close-circle', color: colors.error };
      case 'cancelled':
        return { name: 'ban', color: colors.textTertiary };
      case 'waiting_approval':
        return { name: 'time', color: colors.warning };
      default:
        return { name: 'ellipse-outline', color: colors.textTertiary };
    }
  })();

  if (compact) {
    return (
      <SpringPressable
        scaleTo={0.975}
        style={[
          styles.compactContainer,
          { backgroundColor: colors.cardElevated, borderColor: colors.border },
        ]}
        onPress={onPress}
      >
        <View style={styles.compactHeader}>
          <Text style={[styles.compactLabel, { color: colors.textSecondary }]}>Currently working</Text>
          <StatusBadge label="In progress" variant="info" />
        </View>
        <Text style={[styles.compactTitle, { color: colors.textPrimary }]} numberOfLines={1}>
          {task.title}
        </Text>
        <Text style={[styles.compactDescription, { color: colors.textSecondary }]} numberOfLines={1}>
          {task.description}
        </Text>
        <View style={styles.compactProgress}>
          <ProgressBar progress={task.progress} showLabel />
        </View>
      </SpringPressable>
    );
  }

  return (
    <SpringPressable
      scaleTo={0.985}
      style={[
        styles.container,
        { backgroundColor: colors.card, borderBottomColor: colors.divider },
      ]}
      onPress={onPress}
    >
      <View style={styles.row}>
        <Animated.View style={task.status === 'running' ? spinStyle : undefined}>
          <Ionicons name={iconSpec.name as any} size={24} color={iconSpec.color} />
        </Animated.View>
        <View style={styles.content}>
          <View style={styles.titleRow}>
            <Text style={[styles.title, { color: colors.textPrimary }]} numberOfLines={1}>
              {task.title}
            </Text>
            {task.status === 'running' && (
              <Text style={[styles.percentage, { color: colors.primary }, typography.tabular]}>
                {Math.round(task.progress)}%
              </Text>
            )}
            {task.status === 'waiting_approval' && (
              <StatusBadge label="Approval" variant="warning" />
            )}
            {task.status === 'cancelled' && (
              <Text
                style={[
                  styles.cancelledLabel,
                  {
                    color: colors.textTertiary,
                    backgroundColor: colors.surface,
                    borderColor: colors.border,
                  },
                ]}
              >
                Cancelled
              </Text>
            )}
          </View>
          <Text style={[styles.description, { color: colors.textSecondary }]} numberOfLines={2}>
            {task.description}
          </Text>
          {task.status === 'running' && (
            <View style={styles.progressContainer}>
              <ProgressBar progress={task.progress} />
            </View>
          )}
        </View>
      </View>
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.base,
    borderBottomWidth: 1,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.md,
  },
  content: {
    flex: 1,
  },
  titleRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
  },
  title: {
    ...typography.bodyMedium,
    flex: 1,
  },
  percentage: {
    ...typography.label,
  },
  cancelledLabel: {
    ...typography.labelSmall,
    paddingHorizontal: spacing.sm,
    paddingVertical: 2,
    borderRadius: borderRadius.sm,
    borderWidth: 1,
  },
  description: {
    ...typography.caption,
    marginTop: 2,
  },
  progressContainer: {
    marginTop: spacing.sm,
  },
  compactContainer: {
    borderRadius: borderRadius.xl,
    padding: spacing.base,
    borderWidth: 1,
    shadowColor: '#201812',
    shadowOffset: { width: 0, height: 3 },
    shadowOpacity: 0.06,
    shadowRadius: 10,
    elevation: 2,
  },
  compactHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: spacing.sm,
  },
  compactLabel: {
    ...typography.captionMedium,
  },
  compactTitle: {
    ...typography.subtitle,
  },
  compactDescription: {
    ...typography.caption,
    marginTop: 2,
  },
  compactProgress: {
    marginTop: spacing.md,
  },
});
