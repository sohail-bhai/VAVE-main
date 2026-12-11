import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { ActivityEntry } from '../services/types';
import { spacing, typography, useTheme } from '../theme';

interface ActivityItemProps {
  entry: ActivityEntry;
}

export function ActivityItemComponent({ entry }: ActivityItemProps) {
  const { colors } = useTheme();

  const icon = (() => {
    switch (entry.type) {
      case 'success':
        return { name: 'checkmark-circle', color: colors.success, bg: colors.successLight };
      case 'warning':
        return { name: 'warning', color: colors.warning, bg: colors.warningLight };
      case 'error':
        return { name: 'close-circle', color: colors.error, bg: colors.errorLight };
      case 'approval':
        return { name: 'shield-checkmark', color: colors.primary, bg: colors.primaryLight };
      default:
        return { name: 'pulse', color: colors.primary, bg: colors.primaryLight };
    }
  })();

  return (
    <SpringPressable scaleTo={0.99} haptic="none" style={styles.container}>
      <Text style={[styles.time, { color: colors.textTertiary }, typography.tabular]}>
        {entry.timeLabel}
      </Text>
      <View style={[styles.iconBox, { backgroundColor: icon.bg }]}>
        <Ionicons name={icon.name as any} size={16} color={icon.color} />
      </View>
      <View style={styles.content}>
        <Text style={[styles.title, { color: colors.textPrimary }]}>{entry.title}</Text>
        {entry.description ? (
          <Text style={[styles.description, { color: colors.textSecondary }]}>
            {entry.description}
          </Text>
        ) : null}
      </View>
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    gap: spacing.md,
  },
  time: {
    ...typography.caption,
    width: 58,
    paddingTop: 5,
  },
  iconBox: {
    width: 30,
    height: 30,
    borderRadius: 15,
    alignItems: 'center',
    justifyContent: 'center',
  },
  content: {
    flex: 1,
  },
  title: {
    ...typography.body,
    fontSize: 15,
  },
  description: {
    ...typography.caption,
    marginTop: 2,
  },
});
