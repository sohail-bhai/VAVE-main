import React, { useEffect, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import type { ComponentProps } from 'react';
import { Tabs } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { BlurView } from 'expo-blur';
import { haptics } from '../services/haptics';
import { useAppState } from '../store/AppContext';
import { useTheme } from '../theme';

type TabBarFnProps = Parameters<NonNullable<ComponentProps<typeof Tabs>['tabBar']>>[0];

const ICON_MAP: Record<string, { active: keyof typeof Ionicons.glyphMap; idle: keyof typeof Ionicons.glyphMap }> = {
  index: { active: 'sparkles', idle: 'sparkles-outline' },
  tasks: { active: 'layers', idle: 'layers-outline' },
  files: { active: 'folder-open', idle: 'folder-open-outline' },
  activity: { active: 'pulse', idle: 'pulse-outline' },
  you: { active: 'grid', idle: 'grid-outline' },
};

export function AnimatedTabBar({ state, descriptors, navigation }: TabBarFnProps) {
  const { isDark, colors } = useTheme();
  const { state: appState } = useAppState();
  const insets = useSafeAreaInsets();
  const reduced = useReducedMotion();

  const [barWidth, setBarWidth] = useState(0);
  const count = state.routes.length || 5;
  const horizontalPad = 8;
  const tabWidth = barWidth > 0 ? (barWidth - horizontalPad * 2) / count : 0;

  const pillX = useSharedValue(0);
  const badgePulse = useSharedValue(1);

  useEffect(() => {
    if (tabWidth <= 0) return;
    const targetX = state.index * tabWidth;
    pillX.value = reduced
      ? targetX
      : withSpring(targetX, { damping: 18, stiffness: 260, mass: 0.7 });
  }, [state.index, tabWidth, reduced]);

  useEffect(() => {
    if (appState.approvalCount > 0 && !reduced) {
      badgePulse.value = withRepeat(
        withSequence(
          withTiming(1.18, { duration: 750 }),
          withTiming(1, { duration: 750 }),
        ),
        -1,
        false,
      );
    } else {
      badgePulse.value = 1;
    }
  }, [appState.approvalCount, reduced]);

  const pillStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: pillX.value }],
  }));

  const badgeStyle = useAnimatedStyle(() => ({
    transform: [{ scale: badgePulse.value }],
  }));

  return (
    <View
      style={[
        styles.outer,
        {
          paddingBottom: Math.max(insets.bottom, 10),
          backgroundColor: colors.background,
        },
      ]}
    >
      <View
        onLayout={(e) => setBarWidth(e.nativeEvent.layout.width)}
        style={[
          styles.dock,
          {
            backgroundColor: colors.tabBarBackground,
            borderColor: colors.tabBarBorder,
          },
        ]}
      >
        {Platform.OS === 'ios' && (
          <BlurView
            intensity={45}
            tint={isDark ? 'dark' : 'light'}
            style={StyleSheet.absoluteFill}
          />
        )}

        {tabWidth > 0 && (
          <Animated.View
            pointerEvents="none"
            style={[
              styles.activePill,
              {
                width: tabWidth,
                left: horizontalPad,
                backgroundColor: colors.primaryLight,
              },
              pillStyle,
            ]}
          />
        )}

        {state.routes.map((route, index) => {
          const { options } = descriptors[route.key];
          const label =
            options.tabBarLabel !== undefined
              ? String(options.tabBarLabel)
              : options.title !== undefined
              ? options.title
              : route.name;
          const focused = state.index === index;
          const iconPair = ICON_MAP[route.name] ?? { active: 'ellipse', idle: 'ellipse-outline' };
          const tint = focused ? colors.tabBarActive : colors.tabBarInactive;
          const showBadge = route.name === 'you' && appState.approvalCount > 0;

          const onPress = () => {
            haptics.selection();
            const event = navigation.emit({
              type: 'tabPress',
              target: route.key,
              canPreventDefault: true,
            });
            if (!focused && !event.defaultPrevented) {
              navigation.navigate(route.name);
            }
          };

          return (
            <TabButton
              key={route.key}
              label={label}
              icon={focused ? iconPair.active : iconPair.idle}
              tint={tint}
              focused={focused}
              reduced={reduced}
              showBadge={showBadge}
              badgeCount={appState.approvalCount}
              badgeBg={colors.notificationBadge}
              badgeStyle={badgeStyle}
              onPress={onPress}
              onLongPress={() => {
                navigation.emit({ type: 'tabLongPress', target: route.key });
              }}
            />
          );
        })}
      </View>
    </View>
  );
}

interface TabButtonProps {
  label: string;
  icon: keyof typeof Ionicons.glyphMap;
  tint: string;
  focused: boolean;
  reduced: boolean;
  showBadge: boolean;
  badgeCount: number;
  badgeBg: string;
  badgeStyle: any;
  onPress: () => void;
  onLongPress: () => void;
}

function TabButton({
  label,
  icon,
  tint,
  focused,
  reduced,
  showBadge,
  badgeCount,
  badgeBg,
  badgeStyle,
  onPress,
  onLongPress,
}: TabButtonProps) {
  const iconScale = useSharedValue(1);

  useEffect(() => {
    if (focused && !reduced) {
      iconScale.value = withSequence(
        withSpring(1.18, { damping: 10, stiffness: 360 }),
        withSpring(1, { damping: 14, stiffness: 280 }),
      );
    }
  }, [focused, reduced]);

  const iconAnimStyle = useAnimatedStyle(() => ({
    transform: [{ scale: iconScale.value }],
  }));

  return (
    <Pressable
      onPress={onPress}
      onLongPress={onLongPress}
      accessibilityRole="tab"
      accessibilityState={{ selected: focused }}
      style={styles.tabBtn}
    >
      <Animated.View style={iconAnimStyle}>
        <Ionicons name={icon} size={21} color={tint} />
        {showBadge && (
          <Animated.View style={[styles.badge, { backgroundColor: badgeBg }, badgeStyle]}>
            <Text style={styles.badgeText}>{badgeCount > 9 ? '9+' : badgeCount}</Text>
          </Animated.View>
        )}
      </Animated.View>
      <Text
        style={[
          styles.label,
          { color: tint, fontWeight: focused ? '700' : '500' },
        ]}
        numberOfLines={1}
      >
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  outer: {
    paddingHorizontal: 14,
    paddingTop: 6,
  },
  dock: {
    flexDirection: 'row',
    alignItems: 'center',
    height: 66,
    borderRadius: 24,
    borderWidth: 1,
    paddingHorizontal: 8,
    overflow: 'hidden',
    shadowColor: '#201812',
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.08,
    shadowRadius: 16,
    elevation: 6,
  },
  activePill: {
    position: 'absolute',
    height: 50,
    borderRadius: 18,
  },
  tabBtn: {
    flex: 1,
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
  },
  label: {
    fontSize: 11,
  },
  badge: {
    position: 'absolute',
    top: -4,
    right: -8,
    minWidth: 16,
    height: 16,
    borderRadius: 8,
    paddingHorizontal: 4,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeText: {
    color: '#FFFFFF',
    fontSize: 10,
    fontWeight: '700',
  },
});
