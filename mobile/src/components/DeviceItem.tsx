import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { Device } from '../services/types';
import { spacing, typography, useTheme } from '../theme';

interface DeviceItemProps {
  device: Device;
  onPress?: () => void;
}

function getDeviceIcon(type: Device['type']): string {
  switch (type) {
    case 'laptop': return 'laptop-outline';
    case 'desktop': return 'desktop-outline';
    case 'phone': return 'phone-portrait-outline';
    case 'server': return 'server-outline';
    case 'tablet': return 'tablet-portrait-outline';
    default: return 'hardware-chip-outline';
  }
}

export function DeviceItemComponent({ device, onPress }: DeviceItemProps) {
  const { colors } = useTheme();

  const statusColor =
    device.status === 'online'
      ? colors.success
      : device.status === 'connected'
      ? colors.primary
      : colors.textTertiary;

  const statusLabel =
    device.status === 'online'
      ? 'Online'
      : device.status === 'connected'
      ? 'Connected'
      : 'Offline';

  return (
    <SpringPressable
      scaleTo={0.985}
      style={[styles.container, { borderBottomColor: colors.divider }]}
      onPress={onPress}
    >
      <Ionicons name={getDeviceIcon(device.type) as any} size={22} color={colors.textSecondary} />
      <Text style={[styles.name, { color: colors.textPrimary }]}>{device.name}</Text>
      <View style={styles.statusContainer}>
        <View style={[styles.dot, { backgroundColor: statusColor }]} />
        <Text style={[styles.status, { color: statusColor }]}>{statusLabel}</Text>
      </View>
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.base,
    minHeight: 56,
    gap: spacing.md,
    borderBottomWidth: 1,
  },
  name: {
    ...typography.body,
    flex: 1,
  },
  statusContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  dot: {
    width: 8,
    height: 8,
    borderRadius: 4,
  },
  status: {
    ...typography.captionMedium,
  },
});
