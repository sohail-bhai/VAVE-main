import { Ionicons } from '@expo/vector-icons';
import * as Linking from 'expo-linking';
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import Animated, { FadeInDown, FadeInLeft, FadeInRight } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { LinearGradient } from 'expo-linear-gradient';

import { ApiError, getHost } from '../src/api/client';
import { sessionService } from '../src/api/session';
import { SpringPressable } from '../src/components/SpringPressable';
import { VaveOrb } from '../src/components/VaveOrb';
import { haptics } from '../src/services/haptics';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

type Step = 'address' | 'code';

function parseHostOrPairLink(raw: string): { host: string; code?: string } {
  const trimmed = raw.trim();
  const hashMatch = trimmed.match(/#pair=([A-Za-z0-9-]+)/);
  const queryCodeMatch = trimmed.match(/[?&]code=([A-Za-z0-9-]+)/);
  const code = hashMatch?.[1] || queryCodeMatch?.[1];
  const cleanedHost = trimmed
    .replace(/#.*$/, '')
    .replace(/\/m\/?$/, '')
    .replace(/^vave:\/\/pair\?host=/i, '');
  try {
    if (/^https?:\/\//i.test(cleanedHost)) {
      const parsed = new URL(cleanedHost);
      return { host: `${parsed.protocol}//${parsed.host}`, code };
    }
  } catch {}
  return { host: cleanedHost, code };
}

export default function ConnectScreen() {
  const { colors } = useTheme();
  const [step, setStep] = useState<Step>('address');
  const [address, setAddress] = useState('');
  const [code, setCode] = useState('');
  const [name, setName] = useState('OnePlus 12R');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    sessionService.load().then(state => {
      if (state.host) setAddress(state.host);
    });

    const handleUrl = (url: string | null) => {
      if (!url) return;
      const parsed = parseHostOrPairLink(url);
      if (parsed.host) setAddress(parsed.host);
      if (parsed.code) setCode(parsed.code);
    };

    Linking.getInitialURL().then(handleUrl);
    const sub = Linking.addEventListener('url', (ev) => handleUrl(ev.url));
    return () => sub.remove();
  }, []);

  const checkAddress = async () => {
    const parsed = parseHostOrPairLink(address);
    const targetHost = parsed.host || address;
    if (parsed.code) setCode(parsed.code);
    setBusy(true);
    setProblem('');
    try {
      await sessionService.checkHost(targetHost);
      setAddress(targetHost);
      haptics.success();
      setStep('code');
    } catch (error) {
      haptics.error();
      setProblem(
        error instanceof ApiError
          ? `${error.message} Confirm ALINA is running on your PC.`
          : 'Could not reach that computer address.',
      );
    } finally {
      setBusy(false);
    }
  };

  const pair = async () => {
    setBusy(true);
    setProblem('');
    try {
      await sessionService.pair(code, name);
      haptics.success();
      router.replace('/(tabs)');
    } catch (error) {
      haptics.error();
      setProblem(
        error instanceof ApiError
          ? error.status === 403
            ? 'Code wrong or expired. Mint a new pairing code on your PC.'
            : error.message
          : 'Could not complete pairing.',
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <SafeAreaView style={[styles.screen, { backgroundColor: colors.background }]} edges={['top', 'bottom']}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          <Animated.View entering={FadeInDown.duration(400)} style={styles.orbRow}>
            <VaveOrb
              mode={busy ? 'working' : problem ? 'stopped' : 'idle'}
              size={98}
              statusLabel={step === 'address' ? 'Ready to pair' : 'Enter 6-digit code'}
            />
          </Animated.View>

          <Animated.View entering={FadeInDown.delay(70).springify()}>
            <Text style={[styles.title, { color: colors.textPrimary }]}>Connect to ALINA</Text>
            <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
              Run prompts, view your PC screen, approve actions, and share files securely from your phone.
            </Text>
          </Animated.View>

          {step === 'address' ? (
            <Animated.View
              key="step-addr"
              entering={FadeInLeft.springify().damping(18)}
              style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
            >
              <Text style={[styles.label, { color: colors.textPrimary }]}>PC Address or Pairing URL</Text>
              <TextInput
                style={[
                  styles.input,
                  {
                    color: colors.textPrimary,
                    backgroundColor: colors.background,
                    borderColor: colors.border,
                  },
                ]}
                value={address}
                onChangeText={setAddress}
                placeholder="192.168.1.6:8765 or 100.x.x.x:8765"
                placeholderTextColor={colors.textTertiary}
                autoCapitalize="none"
                autoCorrect={false}
                keyboardType="url"
                editable={!busy}
              />
              <Text style={[styles.hint, { color: colors.textSecondary }]}>
                Use Wi-Fi IP at home or Tailscale IP anywhere. You can also paste a #pair= link.
              </Text>
            </Animated.View>
          ) : (
            <Animated.View
              key="step-code"
              entering={FadeInRight.springify().damping(18)}
              style={[styles.card, { backgroundColor: colors.card, borderColor: colors.border }]}
            >
              <Text style={[styles.label, { color: colors.textPrimary }]}>6-Digit Pairing Code</Text>
              <TextInput
                style={[
                  styles.input,
                  styles.codeInput,
                  typography.tabular,
                  {
                    color: colors.textPrimary,
                    backgroundColor: colors.background,
                    borderColor: colors.border,
                  },
                ]}
                value={code}
                onChangeText={setCode}
                placeholder="000000"
                placeholderTextColor={colors.textTertiary}
                keyboardType="number-pad"
                maxLength={6}
                editable={!busy}
              />
              <Text style={[styles.hint, { color: colors.textSecondary }]}>
                Mint a fresh code with python -m assistant.api --pair --port 8765 if needed.
              </Text>

              <Text style={[styles.label, styles.spaced, { color: colors.textPrimary }]}>Phone Name</Text>
              <TextInput
                style={[
                  styles.input,
                  {
                    color: colors.textPrimary,
                    backgroundColor: colors.background,
                    borderColor: colors.border,
                  },
                ]}
                value={name}
                onChangeText={setName}
                placeholder="OnePlus 12R"
                placeholderTextColor={colors.textTertiary}
                editable={!busy}
              />
            </Animated.View>
          )}

          {problem ? (
            <View style={[styles.problem, { backgroundColor: colors.errorLight }]}>
              <Ionicons name="alert-circle-outline" size={18} color={colors.error} />
              <Text style={[styles.problemText, { color: colors.error }]}>{problem}</Text>
            </View>
          ) : null}

          <SpringPressable
            onPress={step === 'address' ? checkAddress : pair}
            disabled={busy || (step === 'address' ? !address.trim() : code.trim().length < 4)}
            haptic="medium"
            style={styles.btnWrap}
          >
            <LinearGradient
              colors={['#E5892D', '#B86A1E']}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 1 }}
              style={[
                styles.button,
                (busy || (step === 'address' ? !address.trim() : code.trim().length < 4)) &&
                  styles.buttonBusy,
              ]}
            >
              {busy ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.buttonText}>
                  {step === 'address' ? 'Continue' : 'Pair & Launch'}
                </Text>
              )}
            </LinearGradient>
          </SpringPressable>

          {step === 'code' ? (
            <SpringPressable
              onPress={() => {
                setStep('address');
                setProblem('');
              }}
              style={styles.backWrap}
            >
              <Text style={[styles.back, { color: colors.primary }]}>Use a different PC address</Text>
            </SpringPressable>
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingTop: spacing.xl },
  orbRow: { alignItems: 'center', marginBottom: spacing.xl },
  title: { ...typography.display, textAlign: 'center' },
  subtitle: {
    ...typography.body,
    textAlign: 'center',
    marginTop: spacing.xs,
    marginBottom: spacing.xl,
  },
  card: {
    borderRadius: borderRadius.xl,
    borderWidth: 1,
    padding: spacing.lg,
  },
  label: { ...typography.label, marginBottom: spacing.sm },
  spaced: { marginTop: spacing.lg },
  input: {
    ...typography.body,
    borderWidth: 1,
    borderRadius: borderRadius.md,
    paddingHorizontal: spacing.base,
    paddingVertical: spacing.md,
  },
  codeInput: {
    fontSize: 26,
    lineHeight: 34,
    letterSpacing: 10,
    textAlign: 'center',
    fontWeight: '700',
    paddingVertical: 14,
    includeFontPadding: false,
  },
  hint: { ...typography.caption, marginTop: spacing.sm },
  problem: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
    borderRadius: borderRadius.md,
    padding: spacing.base,
    marginTop: spacing.base,
  },
  problemText: { ...typography.caption, flex: 1 },
  btnWrap: { marginTop: spacing.xl },
  button: {
    borderRadius: borderRadius.xl,
    minHeight: 54,
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonBusy: { opacity: 0.55 },
  buttonText: { ...typography.button, color: '#FFFFFF' },
  backWrap: { marginTop: spacing.base, minHeight: 44, justifyContent: 'center' },
  back: { ...typography.captionMedium, textAlign: 'center' },
});
