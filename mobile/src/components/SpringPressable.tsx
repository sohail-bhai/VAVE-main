import React from 'react';
import { Pressable, PressableProps, StyleProp, ViewStyle } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
} from 'react-native-reanimated';
import { haptics } from '../services/haptics';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

interface SpringPressableProps extends Omit<PressableProps, 'style'> {
  style?: StyleProp<ViewStyle>;
  scaleTo?: number;
  haptic?: 'light' | 'medium' | 'selection' | 'none';
  children: React.ReactNode;
}

export function SpringPressable({
  style,
  scaleTo = 0.965,
  haptic = 'light',
  onPressIn,
  onPressOut,
  onPress,
  disabled,
  children,
  ...rest
}: SpringPressableProps) {
  const pressed = useSharedValue(1);
  const reduced = useReducedMotion();

  const animatedStyle = useAnimatedStyle(() => ({
    transform: [{ scale: pressed.value }],
  }));

  return (
    <AnimatedPressable
      {...rest}
      disabled={disabled}
      style={[style, animatedStyle]}
      onPressIn={(event) => {
        if (!reduced && !disabled) {
          pressed.value = withSpring(scaleTo, { damping: 16, stiffness: 380, mass: 0.6 });
        }
        onPressIn?.(event);
      }}
      onPressOut={(event) => {
        if (!reduced) {
          pressed.value = withSpring(1, { damping: 14, stiffness: 320, mass: 0.7 });
        }
        onPressOut?.(event);
      }}
      onPress={(event) => {
        if (!disabled) {
          if (haptic === 'light') haptics.light();
          else if (haptic === 'medium') haptics.medium();
          else if (haptic === 'selection') haptics.selection();
        }
        onPress?.(event);
      }}
    >
      {children}
    </AnimatedPressable>
  );
}
