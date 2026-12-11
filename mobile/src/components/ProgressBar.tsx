import React, { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { spacing, borderRadius, typography, useTheme } from '../theme';

interface ProgressBarProps {
  progress: number; // 0-100
  height?: number;
  showLabel?: boolean;
  color?: string;
}

export function ProgressBar({ progress, height = 7, showLabel = false, color }: ProgressBarProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const clamped = Math.min(100, Math.max(0, progress));
  const barColor = color || colors.progressFill;

  const pct = useSharedValue(clamped);
  const shimmer = useSharedValue(-1);

  useEffect(() => {
    pct.value = reduced
      ? clamped
      : withSpring(clamped, { damping: 18, stiffness: 160, mass: 0.7 });
  }, [clamped, reduced]);

  useEffect(() => {
    if (clamped > 0 && clamped < 100 && !reduced) {
      shimmer.value = withRepeat(
        withTiming(2, { duration: 1400, easing: Easing.inOut(Easing.ease) }),
        -1,
        false,
      );
    } else {
      cancelAnimation(shimmer);
      shimmer.value = -1;
    }
  }, [clamped, reduced]);

  const fillStyle = useAnimatedStyle(() => ({
    width: `${pct.value}%`,
  }));

  const shimmerStyle = useAnimatedStyle(() => ({
    opacity: clamped > 0 && clamped < 100 ? 0.38 : 0,
    transform: [{ translateX: shimmer.value * 140 }],
  }));

  return (
    <View style={styles.container}>
      <View style={[styles.track, { height, backgroundColor: colors.progressTrack }]}>
        <Animated.View
          style={[
            styles.fill,
            { height, backgroundColor: barColor },
            fillStyle,
          ]}
        >
          <Animated.View style={[styles.sheen, shimmerStyle]} />
        </Animated.View>
      </View>
      {showLabel && (
        <Text style={[styles.label, { color: colors.textSecondary }, typography.tabular]}>
          {Math.round(clamped)}%
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  track: {
    flex: 1,
    borderRadius: borderRadius.full,
    overflow: 'hidden',
  },
  fill: {
    borderRadius: borderRadius.full,
    overflow: 'hidden',
  },
  sheen: {
    width: 64,
    height: '100%',
    backgroundColor: 'rgba(255, 255, 255, 0.75)',
    borderRadius: borderRadius.full,
  },
  label: {
    fontSize: 13,
    fontWeight: '600',
    minWidth: 36,
    textAlign: 'right',
  },
});
