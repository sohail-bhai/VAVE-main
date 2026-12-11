import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { spacing, typography, useTheme } from '../theme';

interface ProfileCardProps {
  name: string;
  initials: string;
  workspace: string;
}

export function ProfileCard({ name, initials, workspace }: ProfileCardProps) {
  const { colors } = useTheme();

  return (
    <View style={styles.container}>
      <LinearGradient
        colors={['#E5892D', '#B86A1E']}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={styles.avatar}
      >
        <Text style={styles.initials}>{initials}</Text>
      </LinearGradient>
      <View style={styles.info}>
        <Text style={[styles.name, { color: colors.textPrimary }]}>{name}</Text>
        <Text style={[styles.workspace, { color: colors.textSecondary }]}>{workspace}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.xl,
    gap: spacing.base,
  },
  avatar: {
    width: 56,
    height: 56,
    borderRadius: 28,
    justifyContent: 'center',
    alignItems: 'center',
  },
  initials: {
    ...typography.title,
    color: '#FFFFFF',
    fontSize: 22,
  },
  info: {
    flex: 1,
  },
  name: {
    ...typography.title,
  },
  workspace: {
    ...typography.caption,
    marginTop: 2,
  },
});
