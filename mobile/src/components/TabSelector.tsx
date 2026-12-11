import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
} from 'react-native-reanimated';
import { haptics } from '../services/haptics';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface TabSelectorProps {
  tabs: string[];
  activeTab: string;
  onTabChange: (tab: string) => void;
}

export function TabSelector({ tabs, activeTab, onTabChange }: TabSelectorProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const [width, setWidth] = useState(0);
  const pad = 4;
  const slotWidth = width > 0 ? (width - pad * 2) / Math.max(tabs.length, 1) : 0;
  const activeIdx = Math.max(0, tabs.indexOf(activeTab));

  const pillX = useSharedValue(0);

  useEffect(() => {
    if (slotWidth <= 0) return;
    const target = activeIdx * slotWidth;
    pillX.value = reduced
      ? target
      : withSpring(target, { damping: 18, stiffness: 280, mass: 0.7 });
  }, [activeIdx, slotWidth, reduced]);

  const indicatorStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: pillX.value }],
  }));

  return (
    <View
      onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
      style={[
        styles.container,
        { backgroundColor: colors.surface, borderColor: colors.border },
      ]}
    >
      {slotWidth > 0 && (
        <Animated.View
          pointerEvents="none"
          style={[
            styles.activePill,
            {
              left: pad,
              width: slotWidth,
              backgroundColor: colors.cardElevated,
            },
            indicatorStyle,
          ]}
        />
      )}

      {tabs.map((tab) => {
        const isActive = tab === activeTab;
        return (
          <Pressable
            key={tab}
            style={styles.tab}
            onPress={() => {
              haptics.selection();
              onTabChange(tab);
            }}
          >
            <Text
              style={[
                styles.tabText,
                { color: isActive ? colors.primary : colors.textSecondary },
              ]}
            >
              {tab}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    marginHorizontal: spacing.lg,
    marginVertical: spacing.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    padding: 4,
    position: 'relative',
  },
  activePill: {
    position: 'absolute',
    top: 4,
    bottom: 4,
    borderRadius: borderRadius.md,
    shadowColor: '#201812',
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.08,
    shadowRadius: 3,
    elevation: 2,
  },
  tab: {
    flex: 1,
    minHeight: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tabText: {
    ...typography.label,
  },
});
