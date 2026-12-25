import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, StyleSheet, TextInput } from 'react-native';
import Animated, {
  interpolateColor,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { Ionicons } from '@expo/vector-icons';
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
} from 'expo-audio';
import { LinearGradient } from 'expo-linear-gradient';
import { SpringPressable } from './SpringPressable';
import { haptics } from '../services/haptics';
import { systemService } from '../services/system';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface JarvisInputProps {
  onSubmit: (text: string) => void;
  placeholder?: string;
}

export function JarvisInput({ onSubmit, placeholder = 'Ask ALINA anything…' }: JarvisInputProps) {
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  const [text, setText] = useState('');
  const [isFocused, setIsFocused] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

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

  const handleMicToggle = async () => {
    if (transcribing) return;
    if (!recording) {
      try {
        const perm = await requestRecordingPermissionsAsync();
        if (!perm.granted) {
          Alert.alert(
            'Microphone Permission',
            'Allow microphone access so ALINA can transcribe your voice command on your PC.',
          );
          return;
        }
        await setAudioModeAsync({
          allowsRecording: true,
          playsInSilentMode: true,
        });
        await recorder.prepareToRecordAsync();
        recorder.record();
        setRecording(true);
        haptics.medium();
      } catch (error) {
        haptics.error();
        Alert.alert('Mic unavailable', error instanceof Error ? error.message : 'Could not start recording.');
      }
      return;
    }

    setRecording(false);
    setTranscribing(true);
    try {
      await recorder.stop();
      await setAudioModeAsync({ allowsRecording: false });
      const uri = recorder.uri;
      if (!uri) {
        Alert.alert('Voice Command', 'No audio was captured.');
        return;
      }
      const res = await systemService.transcribeVoice(uri, 'voice.m4a', 'audio/mp4');
      const transcript = (res.text || '').trim();
      if (!transcript) {
        Alert.alert('Voice Command', 'Could not hear any speech clearly.');
        return;
      }
      haptics.success();
      setText(prev => (prev.trim() ? `${prev.trim()} ${transcript}` : transcript));
    } catch (error) {
      haptics.error();
      Alert.alert(
        'Voice Transcription Failed',
        error instanceof Error ? error.message : 'PC could not transcribe that audio.',
      );
    } finally {
      setTranscribing(false);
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
        color={recording ? colors.error : isFocused ? colors.primary : colors.textTertiary}
        style={styles.icon}
      />
      <TextInput
        style={[styles.input, { color: colors.textPrimary }]}
        placeholder={
          recording
            ? 'Listening… tap stop when done'
            : transcribing
              ? 'Transcribing on PC…'
              : placeholder
        }
        placeholderTextColor={recording ? colors.error : colors.textTertiary}
        value={text}
        onChangeText={setText}
        onFocus={() => setIsFocused(true)}
        onBlur={() => setIsFocused(false)}
        onSubmitEditing={handleSubmit}
        multiline={false}
        numberOfLines={1}
        returnKeyType="send"
        editable={!recording && !transcribing}
      />
      <Animated.View style={sendBtnStyle}>
        <SpringPressable
          onPress={hasText ? handleSubmit : () => void handleMicToggle()}
          disabled={transcribing}
          scaleTo={0.9}
          haptic={hasText || recording ? 'medium' : 'light'}
          style={styles.sendWrap}
          accessibilityLabel={hasText ? 'Run command' : recording ? 'Stop recording' : 'Record voice command'}
        >
          <LinearGradient
            colors={
              recording
                ? ['#DC2626', '#991B1B']
                : hasText
                  ? ['#E5892D', '#B86A1E']
                  : [colors.surface, colors.surface]
            }
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={styles.sendPill}
          >
            {transcribing ? (
              <ActivityIndicator size="small" color={colors.primary} />
            ) : (
              <Ionicons
                name={recording ? 'stop' : hasText ? 'arrow-up' : 'mic-outline'}
                size={18}
                color={recording || hasText ? '#FFFFFF' : colors.textSecondary}
              />
            )}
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
