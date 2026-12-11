import React, { useCallback, useEffect, useState } from 'react';
import { AppState, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';

import { openEventStream } from '../../src/api/live';
import { ProgressBar } from '../../src/components/ProgressBar';
import { SpringPressable } from '../../src/components/SpringPressable';
import { StatusBadge } from '../../src/components/StatusBadge';
import { haptics } from '../../src/services/haptics';
import { tasksService } from '../../src/services/tasks';
import { Task, TaskStep } from '../../src/services/types';
import { borderRadius, spacing, typography, useTheme } from '../../src/theme';

export default function TaskDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { colors } = useTheme();
  const [task, setTask] = useState<Task | null>(null);
  const [problem, setProblem] = useState('');
  const [focused, setFocused] = useState(true);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');

  useEffect(() => {
    const sub = AppState.addEventListener('change', nextState => {
      setAppActive(nextState === 'active');
    });
    return () => sub.remove();
  }, []);

  const loadTask = useCallback(async () => {
    if (!id) return;
    try {
      const data = await tasksService.getTask(id);
      if (data) setTask(data);
      setProblem('');
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not reach your PC.');
    }
  }, [id]);

  const taskIsActive = !task || ['running', 'pending', 'waiting_approval'].includes(task.status);

  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      if (!appActive) {
        return () => setFocused(false);
      }
      loadTask();
      const close = openEventStream({ taskId: id, onEvent: () => loadTask() });
      return () => {
        setFocused(false);
        close();
      };
    }, [appActive, id, loadTask]),
  );

  useEffect(() => {
    if (!focused || !appActive || !taskIsActive) return;
    const interval = setInterval(loadTask, 45000);
    return () => clearInterval(interval);
  }, [focused, appActive, taskIsActive, loadTask]);

  const handleCancel = async () => {
    if (!id) return;
    try {
      await tasksService.cancelTask(id);
      haptics.warning();
    } catch (error) {
      haptics.error();
      setProblem(error instanceof Error ? error.message : 'Could not stop the task.');
    }
    loadTask();
  };

  if (!task) {
    return (
      <View style={[styles.pending, { backgroundColor: colors.background }]}>
        <Text style={[styles.pendingText, { color: colors.textSecondary }]}>
          {problem || 'Loading this task...'}
        </Text>
      </View>
    );
  }

  const isActive = ['running', 'pending', 'waiting_approval'].includes(task.status);

  const stepIcon = (status: TaskStep['status']) => {
    switch (status) {
      case 'completed':
        return { name: 'checkmark-circle', color: colors.success };
      case 'running':
        return { name: 'sync-circle', color: colors.primary };
      case 'failed':
        return { name: 'close-circle', color: colors.error };
      default:
        return { name: 'ellipse-outline', color: colors.textTertiary };
    }
  };

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.surface }]}
      contentContainerStyle={styles.content}
    >
      <Animated.View
        entering={FadeInDown.springify()}
        style={[styles.headerCard, { backgroundColor: colors.card, borderColor: colors.border }]}
      >
        <View style={styles.topRow}>
          <StatusBadge
            label={task.status.replace(/_/g, ' ')}
            variant={
              task.status === 'completed'
                ? 'success'
                : task.status === 'failed'
                ? 'error'
                : task.status === 'waiting_approval'
                ? 'warning'
                : 'info'
            }
          />
        </View>
        <Text style={[styles.taskTitle, { color: colors.textPrimary }]}>{task.title}</Text>
        <Text style={[styles.taskDescription, { color: colors.textSecondary }]}>
          {task.description}
        </Text>

        {isActive && (
          <View style={styles.progressSection}>
            <ProgressBar progress={task.progress} height={8} showLabel />
          </View>
        )}

        {task.status === 'completed' && task.result && (
          <View style={[styles.resultBanner, { backgroundColor: colors.successLight }]}>
            <Ionicons name="checkmark-circle" size={20} color={colors.success} />
            <Text style={[styles.resultText, { color: colors.success }]}>{task.result}</Text>
          </View>
        )}

        {task.status === 'cancelled' && (
          <View
            style={[
              styles.cancelledBanner,
              { backgroundColor: colors.surface, borderColor: colors.border },
            ]}
          >
            <Ionicons name="ban-outline" size={20} color={colors.textSecondary} />
            <Text style={[styles.cancelledText, { color: colors.textSecondary }]}>
              {task.error || 'Cancelled.'}
            </Text>
          </View>
        )}

        {task.status === 'failed' && task.error && (
          <View style={[styles.errorBanner, { backgroundColor: colors.errorLight }]}>
            <Ionicons name="close-circle" size={20} color={colors.error} />
            <Text style={[styles.errorText, { color: colors.error }]}>{task.error}</Text>
          </View>
        )}
      </Animated.View>

      {task.steps.length > 0 && (
        <Animated.View
          entering={FadeInDown.delay(65).springify()}
          style={[styles.stepsSection, { backgroundColor: colors.card, borderColor: colors.border }]}
        >
          <Text style={[styles.stepsTitle, { color: colors.textPrimary }]}>Steps</Text>
          {task.steps.map((step, index) => {
            const icon = stepIcon(step.status);
            const isLast = index === task.steps.length - 1;
            return (
              <View key={step.id} style={styles.stepRow}>
                <View style={styles.stepTimeline}>
                  <Ionicons name={icon.name as any} size={22} color={icon.color} />
                  {!isLast && <View style={[styles.timelineLine, { backgroundColor: colors.border }]} />}
                </View>
                <View style={styles.stepContent}>
                  <Text
                    style={[
                      styles.stepTitle,
                      { color: step.status === 'pending' ? colors.textTertiary : colors.textPrimary },
                    ]}
                  >
                    {step.title}
                  </Text>
                  {step.detail ? (
                    <Text style={[styles.stepAgent, { color: colors.textSecondary }]}>
                      {step.detail}
                    </Text>
                  ) : null}
                </View>
              </View>
            );
          })}
        </Animated.View>
      )}

      {isActive && (
        <View style={styles.actionsSection}>
          <SpringPressable
            haptic="medium"
            style={[styles.cancelButton, { backgroundColor: colors.card, borderColor: colors.error }]}
            onPress={handleCancel}
          >
            <Ionicons name="stop-circle-outline" size={20} color={colors.error} />
            <Text style={[styles.cancelText, { color: colors.error }]}>Cancel Task</Text>
          </SpringPressable>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  pending: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: spacing.xl },
  pendingText: { ...typography.body, textAlign: 'center' },
  container: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.base, paddingBottom: spacing['4xl'] },
  headerCard: { borderRadius: borderRadius.xl, borderWidth: 1, padding: spacing.lg },
  topRow: { flexDirection: 'row', marginBottom: spacing.sm },
  taskTitle: { ...typography.title },
  taskDescription: { ...typography.body, marginTop: spacing.xs },
  progressSection: { marginTop: spacing.base },
  resultBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    padding: spacing.md,
    borderRadius: borderRadius.md,
    marginTop: spacing.base,
    gap: spacing.sm,
  },
  resultText: { ...typography.body, flex: 1 },
  cancelledBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    padding: spacing.md,
    borderRadius: borderRadius.md,
    marginTop: spacing.base,
    gap: spacing.sm,
    borderWidth: 1,
  },
  cancelledText: { ...typography.body, flex: 1 },
  errorBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    padding: spacing.md,
    borderRadius: borderRadius.md,
    marginTop: spacing.base,
    gap: spacing.sm,
  },
  errorText: { ...typography.body, flex: 1 },
  stepsSection: { borderRadius: borderRadius.xl, borderWidth: 1, padding: spacing.lg },
  stepsTitle: { ...typography.subtitle, marginBottom: spacing.base },
  stepRow: { flexDirection: 'row', gap: spacing.md },
  stepTimeline: { alignItems: 'center', width: 24 },
  timelineLine: { width: 2, flex: 1, marginVertical: 4, minHeight: 22 },
  stepContent: { flex: 1, paddingBottom: spacing.base },
  stepTitle: { ...typography.bodyMedium },
  stepAgent: { ...typography.caption, marginTop: 2 },
  actionsSection: { alignItems: 'center', paddingTop: spacing.sm },
  cancelButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
    minHeight: 48,
    paddingHorizontal: spacing.xl,
    borderRadius: borderRadius.full,
    borderWidth: 1.5,
  },
  cancelText: { ...typography.label },
});
