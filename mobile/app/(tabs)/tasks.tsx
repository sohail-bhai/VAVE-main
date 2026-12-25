import React, { useCallback, useEffect, useState } from 'react';
import { Alert, AppState, Modal, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { FadeInDown, LinearTransition } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useRouter } from 'expo-router';

import { openEventStream } from '../../src/api/live';
import { SpringPressable } from '../../src/components/SpringPressable';
import { TabSelector } from '../../src/components/TabSelector';
import { TaskCard } from '../../src/components/TaskCard';
import { haptics } from '../../src/services/haptics';
import { jarvisService } from '../../src/services/jarvis';
import { tasksService } from '../../src/services/tasks';
import { Task } from '../../src/services/types';
import { useAppState } from '../../src/store/AppContext';
import { borderRadius, spacing, typography, useTheme } from '../../src/theme';

export default function TasksScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const { dispatch } = useAppState();
  const [activeTab, setActiveTab] = useState('Active');
  const [tasks, setTasks] = useState<Task[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [createModalVisible, setCreateModalVisible] = useState(false);
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [problem, setProblem] = useState('');
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');

  useEffect(() => {
    const sub = AppState.addEventListener('change', nextState => {
      setAppActive(nextState === 'active');
    });
    return () => sub.remove();
  }, []);

  const loadTasks = useCallback(async () => {
    try {
      setTasks(
        activeTab === 'Active'
          ? await tasksService.getActiveTasks()
          : await tasksService.getCompletedTasks(),
      );
      setProblem('');
    } catch (error) {
      setTasks([]);
      setProblem(error instanceof Error ? error.message : 'Could not reach your PC.');
    }
  }, [activeTab]);

  useFocusEffect(
    useCallback(() => {
      if (!appActive) return;
      loadTasks();
      const close = openEventStream({
        types: [
          'task_created', 'task_started', 'task_completed', 'task_failed',
          'task_cancelled', 'step_finished', 'approval_requested',
          'app_watch_started', 'app_watch_finished',
        ],
        onEvent: () => loadTasks(),
      });
      const interval = setInterval(loadTasks, 90000);
      return () => {
        close();
        clearInterval(interval);
      };
    }, [appActive, loadTasks]),
  );

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadTasks();
    setRefreshing(false);
  };

  const handleCreateTask = async () => {
    if (!newTaskTitle.trim()) {
      Alert.alert('Empty Command', 'Enter a task description for ALINA.');
      return;
    }
    try {
      const task = await jarvisService.processCommand(newTaskTitle);
      dispatch({ type: 'ADD_TASK', payload: task });
      haptics.success();
      setCreateModalVisible(false);
      setNewTaskTitle('');
      loadTasks();
      router.push(`/task/${task.id}`);
    } catch (error) {
      haptics.error();
      Alert.alert(
        'ALINA could not start that',
        error instanceof Error ? error.message : 'Your PC did not answer.',
      );
    }
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <Text style={[styles.title, { color: colors.textPrimary }]}>Tasks</Text>
        <SpringPressable
          style={[styles.addButton, { backgroundColor: colors.primaryLight }]}
          onPress={() => setCreateModalVisible(true)}
          hitSlop={8}
        >
          <Ionicons name="add" size={22} color={colors.primary} />
        </SpringPressable>
      </View>

      <TabSelector
        tabs={['Active', 'Completed']}
        activeTab={activeTab}
        onTabChange={setActiveTab}
      />

      {problem ? (
        <View style={[styles.problemBar, { backgroundColor: colors.errorLight }]}>
          <Text style={[styles.problemText, { color: colors.error }]}>{problem}</Text>
        </View>
      ) : null}

      <Animated.FlatList
        data={tasks}
        keyExtractor={item => item.id}
        itemLayoutAnimation={LinearTransition.springify().damping(18)}
        renderItem={({ item, index }) => (
          <Animated.View entering={FadeInDown.delay(Math.min(index, 6) * 35).springify()}>
            <TaskCard task={item} onPress={() => router.push(`/task/${item.id}`)} />
          </Animated.View>
        )}
        refreshing={refreshing}
        onRefresh={handleRefresh}
        contentContainerStyle={styles.list}
        ListEmptyComponent={
          <View style={styles.empty}>
            <Ionicons name="checkmark-done-circle-outline" size={48} color={colors.textTertiary} />
            <Text style={[styles.emptyText, { color: colors.textPrimary }]}>
              {activeTab === 'Active' ? 'No active tasks' : 'No completed tasks'}
            </Text>
            <Text style={[styles.emptySubtext, { color: colors.textSecondary }]}>
              {activeTab === 'Active' ? 'Tap + or ask ALINA from Home.' : 'Finished tasks will appear here.'}
            </Text>
          </View>
        }
      />

      <Modal
        visible={createModalVisible}
        transparent
        animationType="fade"
        onRequestClose={() => setCreateModalVisible(false)}
      >
        <Pressable style={[styles.overlay, { backgroundColor: colors.overlay }]} onPress={() => setCreateModalVisible(false)}>
          <Pressable
            style={[styles.modalCard, { backgroundColor: colors.cardElevated, borderColor: colors.border }]}
            onPress={e => e.stopPropagation()}
          >
            <View style={styles.modalHeader}>
              <Text style={[styles.modalTitle, { color: colors.textPrimary }]}>New ALINA Task</Text>
              <SpringPressable onPress={() => setCreateModalVisible(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </SpringPressable>
            </View>

            <TextInput
              style={[
                styles.taskInput,
                {
                  color: colors.textPrimary,
                  backgroundColor: colors.background,
                  borderColor: colors.border,
                },
              ]}
              placeholder="What would you like ALINA to run on your PC?"
              placeholderTextColor={colors.textTertiary}
              value={newTaskTitle}
              onChangeText={setNewTaskTitle}
              autoFocus
            />

            <View style={styles.modalActions}>
              <SpringPressable
                style={[styles.cancelBtn, { backgroundColor: colors.surface }]}
                onPress={() => setCreateModalVisible(false)}
              >
                <Text style={[styles.cancelBtnText, { color: colors.textSecondary }]}>Cancel</Text>
              </SpringPressable>
              <SpringPressable
                haptic="medium"
                style={[styles.submitBtn, { backgroundColor: colors.primary }]}
                onPress={handleCreateTask}
              >
                <Text style={styles.submitBtnText}>Run Task</Text>
              </SpringPressable>
            </View>
          </Pressable>
        </Pressable>
      </Modal>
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
    paddingTop: spacing.base,
    paddingBottom: spacing.xs,
  },
  title: { ...typography.titleLarge },
  addButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
  },
  problemBar: {
    marginHorizontal: spacing.lg,
    marginBottom: spacing.sm,
    padding: spacing.md,
    borderRadius: borderRadius.md,
  },
  problemText: { ...typography.caption },
  list: { flexGrow: 1, paddingBottom: spacing['2xl'] },
  empty: { alignItems: 'center', paddingTop: 80, paddingHorizontal: spacing.xl, gap: 6 },
  emptyText: { ...typography.subtitle, marginTop: 8 },
  emptySubtext: { ...typography.caption, textAlign: 'center' },
  overlay: { flex: 1, justifyContent: 'center', padding: spacing.xl },
  modalCard: {
    borderRadius: borderRadius['2xl'],
    borderWidth: 1,
    padding: spacing.xl,
  },
  modalHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: spacing.md,
  },
  modalTitle: { ...typography.title },
  taskInput: {
    ...typography.body,
    borderWidth: 1,
    borderRadius: borderRadius.md,
    padding: spacing.base,
    minHeight: 80,
    textAlignVertical: 'top',
  },
  modalActions: {
    flexDirection: 'row',
    gap: spacing.md,
    marginTop: spacing.lg,
  },
  cancelBtn: {
    flex: 1,
    minHeight: 46,
    borderRadius: borderRadius.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cancelBtnText: { ...typography.button },
  submitBtn: {
    flex: 1,
    minHeight: 46,
    borderRadius: borderRadius.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  submitBtnText: { ...typography.button, color: '#FFFFFF' },
});
