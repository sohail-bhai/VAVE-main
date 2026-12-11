import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface QuickActionProps {
  label: string;
  icon: string;
  onPress: () => void;
}

export function QuickAction({ label, icon, onPress }: QuickActionProps) {
  const { colors } = useTheme();

  return (
    <SpringPressable
      scaleTo={0.94}
      haptic="light"
      style={[
        styles.container,
        {
          backgroundColor: colors.primaryLight,
          borderColor: colors.border,
        },
      ]}
      onPress={onPress}
    >
      <Ionicons name={icon as any} size={16} color={colors.primary} />
      <Text style={[styles.label, { color: colors.primaryDark }]} numberOfLines={1}>
        {label}
      </Text>
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 40,
    borderRadius: borderRadius.full,
    gap: spacing.xs,
    borderWidth: 1,
  },
  label: {
    ...typography.label,
  },
});
