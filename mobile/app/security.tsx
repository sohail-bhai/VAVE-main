import React, { useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { Ionicons } from '@expo/vector-icons';

import { SpringPressable } from '../src/components/SpringPressable';
import { StatusBadge } from '../src/components/StatusBadge';
import { haptics } from '../src/services/haptics';
import { securityService } from '../src/services/security';
import { Permission, SecurityEvent } from '../src/services/types';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

export default function SecurityScreen() {
  const { colors } = useTheme();
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [events, setEvents] = useState<SecurityEvent[]>([]);
  const [rotating, setRotating] = useState(false);
  const [securityStatus, setSecurityStatus] = useState<{ status: string; message: string }>({
    status: 'protected',
    message: '',
  });

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    try {
      setPermissions(await securityService.getPermissions());
      setEvents(await securityService.getSecurityEvents());
      setSecurityStatus(await securityService.getSecurityStatus());
    } catch (error) {
      setPermissions([]);
      setEvents([]);
      setSecurityStatus({
        status: 'warning',
        message: error instanceof Error ? `Cannot check: ${error.message}` : 'Cannot reach PC.',
      });
    }
  };

  const handleEmergencyStop = () => {
    Alert.alert(
      'Emergency Stop',
      'This will immediately stop all ALINA operations on your PC. Continue?',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Stop Everything',
          style: 'destructive',
          onPress: async () => {
            await securityService.emergencyStop();
            haptics.error();
            loadData();
          },
        },
      ],
    );
  };

  const handleRotateToken = async () => {
    setRotating(true);
    try {
      await securityService.rotateToken();
      haptics.success();
      Alert.alert('Token Rotated', 'Issued a fresh device credential and invalidated the old one.');
      loadData();
    } catch (error) {
      haptics.error();
      Alert.alert('Rotation Failed', error instanceof Error ? error.message : 'Try again.');
    } finally {
      setRotating(false);
    }
  };

  const isProtected = securityStatus.status === 'protected';

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.surface }]}
      contentContainerStyle={styles.content}
    >
      <Animated.View
        entering={FadeInDown.springify()}
        style={[styles.statusCard, { backgroundColor: colors.card, borderColor: colors.border }]}
      >
        <View
          style={[
            styles.statusIcon,
            { backgroundColor: isProtected ? colors.successLight : colors.errorLight },
          ]}
        >
          <Ionicons
            name={isProtected ? 'shield-checkmark' : 'hand-left'}
            size={32}
            color={isProtected ? colors.success : colors.error}
          />
        </View>
        <Text style={[styles.statusTitle, { color: colors.textPrimary }]}>
          {isProtected ? 'All Systems Secure' : 'Emergency Stop Active'}
        </Text>
        <StatusBadge
          label={isProtected ? 'Protected' : 'Stopped'}
          variant={isProtected ? 'success' : 'error'}
        />
        {!isProtected && (
          <SpringPressable
            style={[styles.resumeButton, { backgroundColor: colors.surface, borderColor: colors.border }]}
            onPress={async () => {
              await securityService.resumeFromEmergency();
              haptics.success();
              loadData();
              Alert.alert('Resumed', 'ALINA security status returned to Protected.');
            }}
          >
            <Text style={[styles.resumeText, { color: colors.primary }]}>Resume Normal Operations</Text>
          </SpringPressable>
        )}
      </Animated.View>

      <Animated.View
        entering={FadeInDown.delay(45).springify()}
        style={[styles.section, { backgroundColor: colors.card, borderColor: colors.border }]}
      >
        <View style={styles.rotateRow}>
          <View style={{ flex: 1 }}>
            <Text style={[styles.permService, { color: colors.textPrimary }]}>Device Credential</Text>
            <Text style={[styles.permScope, { color: colors.textSecondary }]}>
              Rotate bearer token stored on this phone
            </Text>
          </View>
          <SpringPressable
            onPress={handleRotateToken}
            disabled={rotating}
            style={[styles.rotateBtn, { backgroundColor: colors.primaryLight }]}
          >
            <Text style={[styles.rotateText, { color: colors.primaryDark }]}>
              {rotating ? 'Rotating...' : 'Rotate Key'}
            </Text>
          </SpringPressable>
        </View>
      </Animated.View>

      <Animated.View
        entering={FadeInDown.delay(85).springify()}
        style={[styles.section, { backgroundColor: colors.card, borderColor: colors.border }]}
      >
        <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>Active Permissions</Text>
        {permissions.length === 0 ? (
          <Text style={[styles.permScope, { color: colors.textSecondary }]}>
            No temporary elevated permissions active.
          </Text>
        ) : (
          permissions.map(perm => (
            <View key={perm.id} style={[styles.permRow, { borderBottomColor: colors.divider }]}>
              <View style={styles.permInfo}>
                <Text style={[styles.permService, { color: colors.textPrimary }]}>{perm.service}</Text>
                <Text style={[styles.permScope, { color: colors.textSecondary }]}>{perm.scope}</Text>
              </View>
              <SpringPressable
                onPress={async () => {
                  await securityService.revokePermission(perm.id);
                  haptics.warning();
                  loadData();
                }}
              >
                <Text style={[styles.revokeText, { color: colors.error }]}>Revoke</Text>
              </SpringPressable>
            </View>
          ))
        )}
      </Animated.View>

      <Animated.View
        entering={FadeInDown.delay(125).springify()}
        style={[styles.section, { backgroundColor: colors.card, borderColor: colors.border }]}
      >
        <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>Recent Security Events</Text>
        {events.length === 0 ? (
          <Text style={[styles.permScope, { color: colors.textSecondary }]}>No recent security events.</Text>
        ) : (
          events.map(event => (
            <View key={event.id} style={styles.eventRow}>
              <Ionicons
                name={
                  event.type === 'access_granted'
                    ? 'key-outline'
                    : event.type === 'access_revoked'
                    ? 'lock-closed-outline'
                    : 'eye-outline'
                }
                size={18}
                color={event.severity === 'high' ? colors.error : colors.textSecondary}
              />
              <View style={styles.eventContent}>
                <Text style={[styles.eventText, { color: colors.textPrimary }]}>{event.description}</Text>
                <Text style={[styles.eventTime, { color: colors.textTertiary }, typography.tabular]}>
                  {new Date(event.timestamp).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}
                </Text>
              </View>
            </View>
          ))
        )}
      </Animated.View>

      <SpringPressable
        haptic="medium"
        style={[styles.emergencyButton, { backgroundColor: colors.killSwitch }]}
        onPress={handleEmergencyStop}
      >
        <Ionicons name="hand-left" size={20} color="#FFFFFF" />
        <Text style={styles.emergencyText}>Stop Everything</Text>
      </SpringPressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.base, paddingBottom: spacing['4xl'] },
  statusCard: {
    borderRadius: borderRadius.xl,
    borderWidth: 1,
    padding: spacing.xl,
    alignItems: 'center',
    gap: spacing.sm,
  },
  statusIcon: { width: 56, height: 56, borderRadius: 28, justifyContent: 'center', alignItems: 'center' },
  statusTitle: { ...typography.subtitle },
  resumeButton: {
    marginTop: spacing.sm,
    minHeight: 42,
    paddingHorizontal: spacing.md,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    justifyContent: 'center',
  },
  resumeText: { ...typography.captionMedium },
  section: { borderRadius: borderRadius.xl, borderWidth: 1, padding: spacing.lg },
  sectionTitle: { ...typography.subtitle, marginBottom: spacing.md },
  rotateRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  rotateBtn: { paddingHorizontal: 14, minHeight: 40, borderRadius: borderRadius.full, justifyContent: 'center' },
  rotateText: { ...typography.label },
  permRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: spacing.md,
    borderBottomWidth: 1,
  },
  permInfo: { flex: 1, gap: 2 },
  permService: { ...typography.bodyMedium },
  permScope: { ...typography.caption },
  revokeText: { ...typography.label },
  eventRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md, paddingVertical: spacing.sm },
  eventContent: { flex: 1 },
  eventText: { ...typography.body, fontSize: 14 },
  eventTime: { ...typography.caption, marginTop: 2 },
  emergencyButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
    minHeight: 54,
    borderRadius: borderRadius.xl,
    marginTop: spacing.xs,
  },
  emergencyText: { ...typography.button, color: '#FFFFFF' },
});
