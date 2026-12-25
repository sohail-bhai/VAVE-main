import React, { useEffect, useState } from 'react';
import { Alert, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';

import { DeviceItemComponent } from '../src/components/DeviceItem';
import { SpringPressable } from '../src/components/SpringPressable';
import { devicesService } from '../src/services/devices';
import { haptics } from '../src/services/haptics';
import { Device } from '../src/services/types';
import { borderRadius, spacing, typography, useTheme } from '../src/theme';

export default function DevicesScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const [devices, setDevices] = useState<Device[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<Device | null>(null);
  const [modalVisible, setModalVisible] = useState(false);

  useEffect(() => {
    loadDevices();
  }, []);

  const loadDevices = async () => {
    try {
      setDevices(await devicesService.getDevices());
    } catch (error) {
      setDevices([]);
      Alert.alert(
        'Could not reach ALINA',
        error instanceof Error ? error.message : 'Your PC did not answer.',
      );
    }
  };

  const handleDevicePress = (device: Device) => {
    haptics.light();
    setSelectedDevice(device);
    setModalVisible(true);
  };

  const handleUnpair = async () => {
    if (!selectedDevice) return;
    const target = selectedDevice;
    setModalVisible(false);
    try {
      await devicesService.unpair(target.id);
      haptics.warning();
      Alert.alert('Revoked', `${target.name} has been unpaired.`);
      loadDevices();
    } catch (error) {
      haptics.error();
      Alert.alert('Revoke Failed', error instanceof Error ? error.message : 'Try again.');
    }
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <SpringPressable style={styles.backButton} onPress={() => router.back()} hitSlop={8}>
          <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
        </SpringPressable>
        <Text style={[styles.headerTitle, { color: colors.textPrimary }]}>My Devices</Text>
        <SpringPressable style={styles.addButton} onPress={() => router.push('/connect')} hitSlop={8}>
          <Ionicons name="add" size={24} color={colors.primary} />
        </SpringPressable>
      </View>

      <Animated.FlatList
        data={devices}
        keyExtractor={item => item.id}
        renderItem={({ item, index }) => (
          <Animated.View entering={FadeInDown.delay(index * 40).springify()}>
            <DeviceItemComponent device={item} onPress={() => handleDevicePress(item)} />
          </Animated.View>
        )}
        contentContainerStyle={styles.list}
      />

      {selectedDevice && (
        <Modal
          visible={modalVisible}
          transparent
          animationType="fade"
          onRequestClose={() => setModalVisible(false)}
        >
          <Pressable
            style={[styles.overlay, { backgroundColor: colors.overlay }]}
            onPress={() => setModalVisible(false)}
          >
            <Pressable
              style={[styles.modalCard, { backgroundColor: colors.cardElevated, borderColor: colors.border }]}
              onPress={e => e.stopPropagation()}
            >
              <View style={styles.modalHeader}>
                <Ionicons
                  name={
                    selectedDevice.type === 'laptop'
                      ? 'laptop-outline'
                      : selectedDevice.type === 'phone'
                      ? 'phone-portrait-outline'
                      : 'desktop-outline'
                  }
                  size={24}
                  color={colors.primary}
                />
                <View style={styles.modalTitleBox}>
                  <Text style={[styles.modalTitle, { color: colors.textPrimary }]}>{selectedDevice.name}</Text>
                  <Text style={[styles.modalSub, { color: colors.textSecondary }]}>
                    {selectedDevice.os || selectedDevice.type} · {selectedDevice.status.toUpperCase()}
                  </Text>
                </View>
                <SpringPressable onPress={() => setModalVisible(false)}>
                  <Ionicons name="close" size={20} color={colors.textSecondary} />
                </SpringPressable>
              </View>

              <View style={[styles.divider, { backgroundColor: colors.divider }]} />

              <SpringPressable
                style={styles.actionRow}
                onPress={() => {
                  setModalVisible(false);
                  router.push('/(tabs)/files');
                }}
              >
                <Ionicons name="folder-open-outline" size={18} color={colors.primary} />
                <Text style={[styles.actionText, { color: colors.textPrimary }]}>Browse shared PC files</Text>
              </SpringPressable>

              <SpringPressable
                style={styles.actionRow}
                onPress={() => {
                  setModalVisible(false);
                  Alert.alert(
                    `${selectedDevice.name} Capabilities`,
                    `Status: ${selectedDevice.status}\nCapabilities: ${(selectedDevice.capabilities || []).join(', ') || 'Standard'}`,
                  );
                }}
              >
                <Ionicons name="information-circle-outline" size={18} color={colors.textPrimary} />
                <Text style={[styles.actionText, { color: colors.textPrimary }]}>View details</Text>
              </SpringPressable>

              {selectedDevice.type === 'phone' || selectedDevice.type === 'tablet' ? (
                <SpringPressable style={styles.actionRow} onPress={handleUnpair}>
                  <Ionicons name="trash-outline" size={18} color={colors.error} />
                  <Text style={[styles.actionText, { color: colors.error }]}>Revoke device access</Text>
                </SpringPressable>
              ) : null}
            </Pressable>
          </Pressable>
        </Modal>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
  },
  backButton: { width: 40, height: 40, justifyContent: 'center', alignItems: 'center' },
  headerTitle: { ...typography.title },
  addButton: { width: 40, height: 40, justifyContent: 'center', alignItems: 'center' },
  list: { flexGrow: 1 },
  overlay: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: spacing.xl },
  modalCard: { width: '100%', borderRadius: borderRadius.xl, borderWidth: 1, padding: spacing.xl },
  modalHeader: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  modalTitleBox: { flex: 1 },
  modalTitle: { ...typography.subtitle },
  modalSub: { ...typography.caption, marginTop: 2 },
  divider: { height: 1, marginVertical: spacing.md },
  actionRow: { flexDirection: 'row', alignItems: 'center', minHeight: 46, gap: spacing.md },
  actionText: { ...typography.bodyMedium },
});
