import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown, LinearTransition } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';

import { openEventStream } from '../../src/api/live';
import { toActivity } from '../../src/api/mappers';
import { ActivityItemComponent } from '../../src/components/ActivityItem';
import { StatusBadge } from '../../src/components/StatusBadge';
import { activityService } from '../../src/services/activity';
import { ActivityEntry } from '../../src/services/types';
import { borderRadius, spacing, typography, useTheme } from '../../src/theme';

export default function ActivityScreen() {
  const { colors } = useTheme();
  const [activity, setActivity] = useState<ActivityEntry[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [live, setLive] = useState(false);
  const [problem, setProblem] = useState('');

  const loadActivity = useCallback(async () => {
    try {
      setActivity(await activityService.getActivity());
      setProblem('');
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not reach your PC.');
    }
  }, []);

  useEffect(() => {
    loadActivity();
    const close = openEventStream({
      onEvent: event =>
        setActivity(current => {
          const entry = toActivity(event);
          if (current.some(item => item.id === entry.id)) return current;
          return [entry, ...current].slice(0, 200);
        }),
      onStatus: setLive,
    });
    return close;
  }, [loadActivity]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadActivity();
    setRefreshing(false);
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <Text style={[styles.title, { color: colors.textPrimary }]}>Activity</Text>
        <StatusBadge label={live ? 'Live stream' : 'Synced'} variant={live ? 'success' : 'default'} />
      </View>

      {problem ? (
        <View style={[styles.errorBar, { backgroundColor: colors.errorLight }]}>
          <Text style={[styles.errorText, { color: colors.error }]}>{problem}</Text>
        </View>
      ) : null}

      <Animated.FlatList
        data={activity}
        keyExtractor={item => item.id}
        itemLayoutAnimation={LinearTransition.springify().damping(18)}
        renderItem={({ item, index }) => (
          <Animated.View entering={FadeInDown.delay(Math.min(index, 8) * 30).springify()}>
            <ActivityItemComponent entry={item} />
          </Animated.View>
        )}
        refreshing={refreshing}
        onRefresh={handleRefresh}
        contentContainerStyle={styles.list}
        ItemSeparatorComponent={() => (
          <View style={[styles.separator, { backgroundColor: colors.divider }]} />
        )}
        ListEmptyComponent={
          <View style={styles.empty}>
            <Ionicons name="pulse-outline" size={44} color={colors.textTertiary} />
            <Text style={[styles.emptyText, { color: colors.textPrimary }]}>No activity yet</Text>
            <Text style={[styles.emptySubtext, { color: colors.textSecondary }]}>
              Actions ALINA executes on your PC appear here live.
            </Text>
          </View>
        }
      />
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
    paddingBottom: spacing.md,
  },
  title: { ...typography.titleLarge },
  errorBar: {
    marginHorizontal: spacing.lg,
    marginBottom: spacing.sm,
    padding: spacing.md,
    borderRadius: borderRadius.md,
  },
  errorText: { ...typography.caption },
  list: { flexGrow: 1, paddingBottom: spacing['2xl'] },
  separator: { height: 1, marginLeft: spacing.lg },
  empty: { alignItems: 'center', paddingTop: 90, paddingHorizontal: spacing.xl, gap: 6 },
  emptyText: { ...typography.subtitle, marginTop: 8 },
  emptySubtext: { ...typography.caption, textAlign: 'center' },
});
