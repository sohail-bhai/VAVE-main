import React, { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import { borderRadius, spacing, typography, useTheme } from '../theme';

type BadgeVariant = 'success' | 'warning' | 'error' | 'info' | 'default';

interface StatusBadgeProps {
  label: string;
  variant?: BadgeVariant;
  dot?: boolean;
  pulse?: boolean;
}

export function StatusBadge({ label, variant = 'default', dot = true, pulse }: StatusBadgeProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const shouldPulse = pulse ?? (variant === 'info' || variant === 'warning' || variant === 'error');
  const scale = useSharedValue(1);

  const schemeMap: Record<BadgeVariant, { bg: string; text: string; dot: string }> = {
    success: { bg: colors.successLight, text: colors.success, dot: colors.success },
    warning: { bg: colors.warningLight, text: colors.warning, dot: colors.warning },
    error: { bg: colors.errorLight, text: colors.error, dot: colors.error },
    info: { bg: colors.primaryLight, text: colors.primary, dot: colors.primary },
    default: { bg: colors.surface, text: colors.textSecondary, dot: colors.textTertiary },
  };
  const scheme = schemeMap[variant];

  useEffect(() => {
    if (dot && shouldPulse && !reduced) {
      scale.value = withRepeat(
        withSequence(
          withTiming(1.45, { duration: 900 }),
          withTiming(1, { duration: 900 }),
        ),
        -1,
        false,
      );
    } else {
      scale.value = 1;
    }
  }, [dot, shouldPulse, reduced]);

  const dotAnim = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  return (
    <View style={[styles.container, { backgroundColor: scheme.bg }]}>
      {dot && (
        <Animated.View style={[styles.dot, { backgroundColor: scheme.dot }, dotAnim]} />
      )}
      <Text style={[styles.label, { color: scheme.text }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
    borderRadius: borderRadius.full,
    gap: 6,
  },
  dot: {
    width: 6,
    height: 6,
    borderRadius: 3,
  },
  label: {
    ...typography.labelSmall,
  },
});
