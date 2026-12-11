import React, { useEffect } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  cancelAnimation,
  interpolate,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { LinearGradient } from 'expo-linear-gradient';
import { haptics } from '../services/haptics';
import { typography, useTheme } from '../theme';

export type OrbMode = 'idle' | 'working' | 'approval' | 'stopped' | 'offline';

interface VaveOrbProps {
  mode: OrbMode;
  size?: number;
  statusLabel?: string;
  onPress?: () => void;
}

const MODE_PALETTES: Record<OrbMode, { core: [string, string, string]; ring: string; accent: string }> = {
  idle: {
    core: ['#FFE7C8', '#D8822B', '#9D5310'],
    ring: 'rgba(184, 106, 30, 0.35)',
    accent: '#239E72',
  },
  working: {
    core: ['#FFF0D6', '#F39B45', '#C25F11'],
    ring: 'rgba(243, 155, 69, 0.45)',
    accent: '#F39B45',
  },
  approval: {
    core: ['#FFF4CF', '#F5A623', '#B86E06'],
    ring: 'rgba(245, 166, 35, 0.48)',
    accent: '#F5A623',
  },
  stopped: {
    core: ['#FADAD4', '#C9422B', '#872213'],
    ring: 'rgba(201, 66, 43, 0.42)',
    accent: '#C9422B',
  },
  offline: {
    core: ['#D7CFC6', '#8B7968', '#58493B'],
    ring: 'rgba(139, 121, 104, 0.25)',
    accent: '#8B7968',
  },
};

export function VaveOrb({ mode, size = 112, statusLabel, onPress }: VaveOrbProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const palette = MODE_PALETTES[mode];

  const spin = useSharedValue(0);
  const breathe = useSharedValue(0);
  const wave1 = useSharedValue(0);
  const wave2 = useSharedValue(0);
  const tapScale = useSharedValue(1);

  useEffect(() => {
    cancelAnimation(spin);
    cancelAnimation(breathe);
    cancelAnimation(wave1);
    cancelAnimation(wave2);

    if (reduced) {
      spin.value = 0;
      breathe.value = 0;
      wave1.value = 0;
      wave2.value = 0;
      return;
    }

    if (mode === 'working') {
      spin.value = withRepeat(
        withTiming(360, { duration: 3600, easing: Easing.linear }),
        -1,
        false,
      );
      breathe.value = withRepeat(
        withSequence(
          withTiming(1, { duration: 900, easing: Easing.inOut(Easing.ease) }),
          withTiming(0, { duration: 900, easing: Easing.inOut(Easing.ease) }),
        ),
        -1,
        false,
      );
      wave1.value = withRepeat(
        withTiming(1, { duration: 1800, easing: Easing.out(Easing.quad) }),
        -1,
        false,
      );
      wave2.value = withDelay(
        900,
        withRepeat(
          withTiming(1, { duration: 1800, easing: Easing.out(Easing.quad) }),
          -1,
          false,
        ),
      );
    } else if (mode === 'idle' || mode === 'approval') {
      const cycle = mode === 'approval' ? 1400 : 3200;
      spin.value = withRepeat(
        withTiming(360, { duration: mode === 'approval' ? 6000 : 12000, easing: Easing.linear }),
        -1,
        false,
      );
      breathe.value = withRepeat(
        withSequence(
          withTiming(1, { duration: cycle, easing: Easing.inOut(Easing.sin) }),
          withTiming(0, { duration: cycle, easing: Easing.inOut(Easing.sin) }),
        ),
        -1,
        false,
      );
      wave1.value = withRepeat(
        withTiming(1, { duration: mode === 'approval' ? 2000 : 3600, easing: Easing.out(Easing.ease) }),
        -1,
        false,
      );
      wave2.value = 0;
    } else {
      spin.value = withTiming(0, { duration: 400 });
      breathe.value = withTiming(0, { duration: 300 });
      wave1.value = 0;
      wave2.value = 0;
    }
  }, [mode, reduced]);

  const halo1Style = useAnimatedStyle(() => ({
    opacity: mode === 'offline' ? 0 : interpolate(wave1.value, [0, 0.15, 1], [0, 0.42, 0]),
    transform: [{ scale: interpolate(wave1.value, [0, 1], [0.98, 1.56]) }],
  }));

  const halo2Style = useAnimatedStyle(() => ({
    opacity: mode === 'working' ? interpolate(wave2.value, [0, 0.15, 1], [0, 0.36, 0]) : 0,
    transform: [{ scale: interpolate(wave2.value, [0, 1], [0.98, 1.62]) }],
  }));

  const coreStyle = useAnimatedStyle(() => {
    const breathScale = interpolate(breathe.value, [0, 1], [1, mode === 'working' ? 1.07 : 1.045]);
    return {
      transform: [{ scale: breathScale * tapScale.value }],
    };
  });

  const ringStyle = useAnimatedStyle(() => ({
    transform: [{ rotate: `${spin.value}deg` }],
  }));

  const coreSize = size * 0.72;
  const ringSize = size * 0.88;

  return (
    <View style={styles.wrap}>
      <Pressable
        onPressIn={() => {
          if (!reduced) tapScale.value = withSpring(0.91, { damping: 14, stiffness: 360 });
        }}
        onPressOut={() => {
          if (!reduced) tapScale.value = withSpring(1, { damping: 12, stiffness: 280 });
        }}
        onPress={() => {
          haptics.medium();
          onPress?.();
        }}
        accessibilityRole="button"
        accessibilityLabel={statusLabel || `VAVE ${mode}`}
        style={[styles.touchBox, { width: size * 1.45, height: size * 1.15 }]}
      >
        <Animated.View
          pointerEvents="none"
          style={[
            styles.waveRing,
            {
              width: ringSize,
              height: ringSize,
              borderRadius: ringSize / 2,
              borderColor: palette.accent,
            },
            halo1Style,
          ]}
        />
        <Animated.View
          pointerEvents="none"
          style={[
            styles.waveRing,
            {
              width: ringSize,
              height: ringSize,
              borderRadius: ringSize / 2,
              borderColor: palette.core[1],
            },
            halo2Style,
          ]}
        />

        <Animated.View
          style={[
            styles.orbOuter,
            {
              width: ringSize,
              height: ringSize,
              borderRadius: ringSize / 2,
              borderColor: palette.ring,
            },
            coreStyle,
          ]}
        >
          <Animated.View style={[StyleSheet.absoluteFill, ringStyle]}>
            <LinearGradient
              colors={['transparent', palette.accent, 'transparent']}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 1 }}
              style={[styles.orbitalArc, { borderRadius: ringSize / 2 }]}
            />
          </Animated.View>

          <LinearGradient
            colors={palette.core}
            start={{ x: 0.15, y: 0.1 }}
            end={{ x: 0.9, y: 0.95 }}
            style={[
              styles.core,
              {
                width: coreSize,
                height: coreSize,
                borderRadius: coreSize / 2,
              },
            ]}
          >
            {/* Geometric V mark inside the orb */}
            <View style={styles.vMark}>
              <View style={[styles.vArm, styles.vLeft]} />
              <View style={[styles.vArm, styles.vRight]} />
            </View>
          </LinearGradient>
        </Animated.View>
      </Pressable>

      {statusLabel ? (
        <View style={[styles.labelPill, { backgroundColor: colors.surface, borderColor: colors.border }]}>
          <View style={[styles.statusDot, { backgroundColor: palette.accent }]} />
          <Text style={[styles.statusText, { color: colors.textSecondary }]}>{statusLabel}</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  touchBox: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  waveRing: {
    position: 'absolute',
    borderWidth: 2,
  },
  orbOuter: {
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1.5,
    padding: 4,
  },
  orbitalArc: {
    flex: 1,
    opacity: 0.28,
  },
  core: {
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#B86A1E',
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.32,
    shadowRadius: 16,
    elevation: 8,
  },
  vMark: {
    width: 30,
    height: 22,
    alignItems: 'center',
    justifyContent: 'center',
  },
  vArm: {
    position: 'absolute',
    width: 4.5,
    height: 22,
    borderRadius: 3,
    backgroundColor: 'rgba(255, 255, 255, 0.95)',
  },
  vLeft: {
    transform: [{ translateX: -5 }, { rotate: '-22deg' }],
  },
  vRight: {
    transform: [{ translateX: 5 }, { rotate: '22deg' }],
  },
  labelPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 5,
    borderRadius: 999,
    borderWidth: 1,
    marginTop: 6,
  },
  statusDot: {
    width: 7,
    height: 7,
    borderRadius: 4,
  },
  statusText: {
    ...typography.captionMedium,
  },
});
