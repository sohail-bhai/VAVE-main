import React, { useEffect, useState } from 'react';
import { StyleSheet, TextInput, View } from 'react-native';
import Animated, {
  interpolateColor,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { Ionicons } from '@expo/vector-icons';
import { LinearGradient } from 'expo-linear-gradient';
import { SpringPressable } from './SpringPressable';
import { haptics } from '../services/haptics';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface JarvisInputProps {
  onSubmit: (text: string) => void;
  placeholder?: string;
}

export function JarvisInput({ onSubmit, placeholder = 'Ask VAVE anything…' }: JarvisInputProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const [text, setText] = useState('');
  const [isFocused, setIsFocused] = useState(false);

  const focusAnim = useSharedValue(0);
  const sendPop = useSharedValue(0);

  useEffect(() => {
    focusAnim.value = reduced
      ? (isFocused ? 1 : 0)
      : withTiming(isFocused ? 1 : 0, { duration: 180 });
  }, [isFocused, reduced]);

  useEffect(() => {
    const hasText = text.trim().length > 0 ? 1 : 0;
    sendPop.value = reduced
      ? hasText
      : withSpring(hasText, { damping: 14, stiffness: 320 });
  }, [text, reduced]);

  const containerStyle = useAnimatedStyle(() => ({
    borderColor: interpolateColor(focusAnim.value, [0, 1], [colors.border, colors.primary]),
    transform: [{ scale: isFocused ? 1.005 : 1 }],
  }));

  const sendBtnStyle = useAnimatedStyle(() => ({
    transform: [{ scale: 0.9 + sendPop.value * 0.1 }],
  }));

  const handleSubmit = () => {
    if (text.trim()) {
      haptics.medium();
      onSubmit(text.trim());
      setText('');
    }
  };

  const hasText = text.trim().length > 0;

  return (
    <Animated.View
      style={[
        styles.container,
        { backgroundColor: colors.cardElevated },
        containerStyle,
      ]}
    >
      <Ionicons
        name="sparkles-outline"
        size={19}
        color={isFocused ? colors.primary : colors.textTertiary}
        style={styles.icon}
      />
      <TextInput
        style={[styles.input, { color: colors.textPrimary }]}
        placeholder={placeholder}
        placeholderTextColor={colors.textTertiary}
        value={text}
        onChangeText={setText}
        onFocus={() => setIsFocused(true)}
        onBlur={() => setIsFocused(false)}
        onSubmitEditing={handleSubmit}
        multiline={false}
        numberOfLines={1}
        returnKeyType="send"
      />
      <Animated.View style={sendBtnStyle}>
        <SpringPressable
          onPress={handleSubmit}
          scaleTo={0.9}
          haptic={hasText ? 'medium' : 'light'}
          style={styles.sendWrap}
          accessibilityLabel={hasText ? 'Run command' : 'Command'}
        >
          <LinearGradient
            colors={hasText ? ['#E5892D', '#B86A1E'] : [colors.surface, colors.surface]}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={styles.sendPill}
          >
            <Ionicons
              name={hasText ? 'arrow-up' : 'mic-outline'}
              size={18}
              color={hasText ? '#FFFFFF' : colors.textSecondary}
            />
          </LinearGradient>
        </SpringPressable>
      </Animated.View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: borderRadius['2xl'],
    paddingLeft: spacing.base,
    paddingRight: spacing.sm,
    paddingVertical: spacing.sm,
    minHeight: 56,
    borderWidth: 1.5,
    shadowColor: '#201812',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.06,
    shadowRadius: 12,
    elevation: 3,
  },
  icon: {
    marginRight: spacing.sm,
  },
  input: {
    flex: 1,
    ...typography.body,
    lineHeight: 22,
    minHeight: 40,
    paddingVertical: 8,
    includeFontPadding: false,
  },
  sendWrap: {
    marginLeft: spacing.xs,
  },
  sendPill: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
