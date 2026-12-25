import React, { useCallback, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useRouter } from 'expo-router';

import { getHost } from '../../src/api/client';
import { sessionService } from '../../src/api/session';
import { MenuItem } from '../../src/components/MenuItem';
import { ProfileCard } from '../../src/components/ProfileCard';
import { SpringPressable } from '../../src/components/SpringPressable';
import { approvalsService } from '../../src/services/approvals';
import { devicesService } from '../../src/services/devices';
import { haptics } from '../../src/services/haptics';
import { securityService } from '../../src/services/security';
import { systemService } from '../../src/services/system';
import { useGoogleStatus } from '../../src/services/useGoogleStatus';
import { useAppState } from '../../src/store/AppContext';
import { spacing, typography, useTheme } from '../../src/theme';

export default function YouScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const { state, dispatch } = useAppState();
  const [deviceCount, setDeviceCount] = useState(0);
  const [approvalCount, setApprovalCount] = useState(0);
  const [reachable, setReachable] = useState(false);
  const [securityLine, setSecurityLine] = useState('');
  const [focusActive, setFocusActive] = useState(false);
  const google = useGoogleStatus();

  const loadData = useCallback(async () => {
    const [devicesRes, pendingRes, securityRes, overviewRes] = await Promise.allSettled([
      devicesService.getOnlineCount(),
      approvalsService.getPendingApprovals(),
      securityService.getSecurityStatus(),
      systemService.getOverview(),
    ]);

    if (devicesRes.status === 'fulfilled') setDeviceCount(devicesRes.value);
    if (pendingRes.status === 'fulfilled') {
      setApprovalCount(pendingRes.value.length);
      dispatch({ type: 'SET_APPROVAL_COUNT', payload: pendingRes.value.length });
    }
    if (securityRes.status === 'fulfilled') {
      setSecurityLine(securityRes.value.stopped ? 'Stopped' : 'Protected');
    } else {
      setSecurityLine('');
    }
    if (overviewRes.status === 'fulfilled' && overviewRes.value) {
      setFocusActive(!!overviewRes.value.focus?.active);
    }
    setReachable(
      overviewRes.status === 'fulfilled' || securityRes.status === 'fulfilled',
    );
  }, [dispatch]);

  useFocusEffect(
    useCallback(() => {
      loadData();
    }, [loadData]),
  );

  const disconnect = () => {
    haptics.warning();
    Alert.alert(
      'Disconnect this phone?',
      'ALINA keeps running on your PC. You will need a new code to pair again.',
      [
        { text: 'Not now', style: 'cancel' },
        {
          text: 'Disconnect',
          style: 'destructive',
          onPress: async () => {
            await sessionService.disconnect();
            router.replace('/connect');
          },
        },
      ],
    );
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <ScrollView style={styles.container} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          <Text style={[styles.title, { color: colors.textPrimary }]}>Control</Text>
          <SpringPressable
            style={styles.settingsButton}
            onPress={() =>
              Alert.alert(
                'ALINA Android',
                `Connected to ${getHost() || 'not paired yet'}.`,
              )
            }
            hitSlop={8}
          >
            <Ionicons name="settings-outline" size={22} color={colors.textSecondary} />
          </SpringPressable>
        </View>

        <Animated.View entering={FadeInDown.duration(280)}>
          <ProfileCard
            name={state.user.name}
            initials={state.user.initials}
            workspace={state.user.workspace}
          />
        </Animated.View>

        <View style={[styles.divider, { backgroundColor: colors.divider }]} />

        <Animated.View entering={FadeInDown.delay(60).springify()}>
          <MenuItem
            icon="desktop-outline"
            iconColor={colors.primary}
            label="PC Remote & Live Screen"
            value={focusActive ? 'Focus On' : reachable ? 'Live' : 'Offline'}
            onPress={() => router.push('/remote')}
          />
          <MenuItem
            icon="laptop-outline"
            label="My Devices"
            value={reachable ? `${deviceCount} online` : 'Unknown'}
            onPress={() => router.push('/devices')}
          />
          <MenuItem
            icon="logo-google"
            iconColor={google.revoked ? colors.error : '#4285F4'}
            label="Google Workspace"
            value={
              google.loading
                ? 'Checking'
                : google.revoked
                  ? 'Reconnect'
                  : google.connected
                    ? 'Connected'
                    : 'Not connected'
            }
            onPress={() => router.push('/google' as any)}
          />
          <MenuItem
            icon="shield-checkmark-outline"
            label="Approvals"
            badge={approvalCount}
            onPress={() => router.push('/approvals')}
          />
          <MenuItem
            icon="airplane-outline"
            label="While I'm Away"
            value="Configure"
            onPress={() => router.push('/away' as any)}
          />
          <MenuItem
            icon="lock-closed-outline"
            label="Security & Token Rotation"
            value={securityLine || 'Unknown'}
            onPress={() => router.push('/security')}
          />
        </Animated.View>

        <View style={[styles.sectionDivider, { backgroundColor: colors.surface }]} />

        <Animated.View entering={FadeInDown.delay(110).springify()}>
          <MenuItem
            icon="link-outline"
            label="Update PC Address"
            value={getHost() ? getHost().replace(/^https?:\/\//, '') : 'Pair'}
            onPress={() => router.push('/connect')}
          />
          <MenuItem
            icon="log-out-outline"
            label="Disconnect this phone"
            destructive
            onPress={disconnect}
          />
        </Animated.View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  container: { flex: 1 },
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.base,
    paddingBottom: spacing.xs,
  },
  title: { ...typography.titleLarge },
  settingsButton: { padding: spacing.xs },
  divider: { height: 1, marginHorizontal: spacing.lg },
  sectionDivider: { height: 10, marginVertical: spacing.sm },
});
