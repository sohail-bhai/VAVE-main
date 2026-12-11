import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { spacing, typography, useTheme } from '../theme';

interface MenuItemProps {
  icon: string;
  iconColor?: string;
  label: string;
  value?: string;
  badge?: number;
  onPress?: () => void;
  destructive?: boolean;
}

export function MenuItem({
  icon,
  iconColor,
  label,
  value,
  badge,
  onPress,
  destructive,
}: MenuItemProps) {
  const { colors } = useTheme();

  return (
    <SpringPressable
      scaleTo={0.985}
      style={[styles.container, { borderBottomColor: colors.divider }]}
      onPress={onPress}
    >
      <Ionicons
        name={icon as any}
        size={20}
        color={destructive ? colors.error : (iconColor || colors.textSecondary)}
      />
      <Text style={[styles.label, { color: destructive ? colors.error : colors.textPrimary }]}>
        {label}
      </Text>
      <View style={styles.right}>
        {value ? <Text style={[styles.value, { color: colors.textSecondary }]}>{value}</Text> : null}
        {badge !== undefined && badge > 0 ? (
          <View style={[styles.badge, { backgroundColor: colors.notificationBadge }]}>
            <Text style={styles.badgeText}>{badge}</Text>
          </View>
        ) : null}
        <Ionicons name="chevron-forward" size={16} color={colors.textTertiary} />
      </View>
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.base,
    minHeight: 54,
    gap: spacing.md,
    borderBottomWidth: 1,
  },
  label: {
    ...typography.body,
    flex: 1,
  },
  right: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  value: {
    ...typography.caption,
  },
  badge: {
    minWidth: 20,
    height: 20,
    borderRadius: 10,
    justifyContent: 'center',
    alignItems: 'center',
    paddingHorizontal: 6,
  },
  badgeText: {
    color: '#FFFFFF',
    fontSize: 11,
    fontWeight: '700',
  },
});
