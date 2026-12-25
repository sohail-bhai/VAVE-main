import React from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn, SlideInDown } from 'react-native-reanimated';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { ApprovalRequest } from '../services/types';
import { haptics } from '../services/haptics';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface ApprovalSheetProps {
  approval: ApprovalRequest | null;
  visible: boolean;
  onApprove: () => void;
  onDeny: () => void;
  onClose: () => void;
}

export function ApprovalSheet({ approval, visible, onApprove, onDeny, onClose }: ApprovalSheetProps) {
  const { colors } = useTheme();
  if (!approval) return null;

  return (
    <Modal visible={visible} transparent animationType="none" onRequestClose={onClose}>
      <Animated.View entering={FadeIn.duration(180)} style={[styles.overlay, { backgroundColor: colors.overlay }]}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} />
        <Animated.View
          entering={SlideInDown.springify().damping(18).stiffness(210)}
          style={[styles.sheet, { backgroundColor: colors.cardElevated }]}
        >
          <View style={[styles.handleBar, { backgroundColor: colors.border }]} />

          <View style={styles.header}>
            <View style={[styles.iconCircle, { backgroundColor: colors.primaryLight }]}>
              <Ionicons name="shield-checkmark" size={26} color={colors.primary} />
            </View>
            <Text style={[styles.headerTitle, { color: colors.textPrimary }]}>
              ALINA needs your approval
            </Text>
          </View>

          <Text style={[styles.description, { color: colors.textSecondary }]}>
            {approval.description}
          </Text>

          <View style={[styles.metadataContainer, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            {Object.entries(approval.metadata).map(([key, value]) => (
              <View key={key} style={styles.metadataRow}>
                <Text style={[styles.metadataKey, { color: colors.textSecondary }]}>{key}</Text>
                <Text style={[styles.metadataValue, { color: colors.textPrimary }]}>{String(value)}</Text>
              </View>
            ))}
          </View>

          <View style={styles.actions}>
            <SpringPressable
              haptic="medium"
              style={[
                styles.denyButton,
                { backgroundColor: colors.surface, borderColor: colors.border },
              ]}
              onPress={() => {
                haptics.warning();
                onDeny();
              }}
            >
              <Text style={[styles.denyText, { color: colors.textSecondary }]}>Not Now</Text>
            </SpringPressable>
            <SpringPressable
              haptic="medium"
              style={[styles.approveButton, { backgroundColor: colors.success }]}
              onPress={() => {
                haptics.success();
                onApprove();
              }}
            >
              <Text style={styles.approveText}>Approve</Text>
            </SpringPressable>
          </View>
        </Animated.View>
      </Animated.View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    justifyContent: 'flex-end',
  },
  sheet: {
    borderTopLeftRadius: borderRadius['2xl'],
    borderTopRightRadius: borderRadius['2xl'],
    padding: spacing.xl,
    paddingBottom: spacing['3xl'],
    shadowColor: '#000',
    shadowOffset: { width: 0, height: -6 },
    shadowOpacity: 0.2,
    shadowRadius: 20,
    elevation: 16,
  },
  handleBar: {
    width: 38,
    height: 4,
    borderRadius: 2,
    alignSelf: 'center',
    marginBottom: spacing.xl,
  },
  header: {
    alignItems: 'center',
    marginBottom: spacing.md,
  },
  iconCircle: {
    width: 54,
    height: 54,
    borderRadius: 27,
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: spacing.md,
  },
  headerTitle: {
    ...typography.title,
    textAlign: 'center',
  },
  description: {
    ...typography.body,
    textAlign: 'center',
    marginBottom: spacing.xl,
  },
  metadataContainer: {
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    padding: spacing.base,
    marginBottom: spacing.xl,
    gap: spacing.md,
  },
  metadataRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  metadataKey: {
    ...typography.caption,
  },
  metadataValue: {
    ...typography.label,
  },
  actions: {
    flexDirection: 'row',
    gap: spacing.md,
  },
  denyButton: {
    flex: 1,
    minHeight: 48,
    justifyContent: 'center',
    alignItems: 'center',
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  approveButton: {
    flex: 1,
    minHeight: 48,
    justifyContent: 'center',
    alignItems: 'center',
    borderRadius: borderRadius.lg,
  },
  denyText: {
    ...typography.button,
  },
  approveText: {
    ...typography.button,
    color: '#FFFFFF',
  },
});
