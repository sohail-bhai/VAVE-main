import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SpringPressable } from './SpringPressable';
import { FileItem as FileItemType } from '../services/types';
import { borderRadius, spacing, typography, useTheme } from '../theme';

interface FileItemProps {
  file: FileItemType;
  onPress?: () => void;
  onMore?: () => void;
}

export function FileItemComponent({ file, onPress, onMore }: FileItemProps) {
  const { colors } = useTheme();

  const icon = (() => {
    switch (file.type) {
      case 'folder':
        return { name: 'folder', bg: colors.primaryLight, color: colors.primary };
      case 'presentation':
        return { name: 'easel', bg: colors.errorLight, color: colors.filePresentation };
      case 'pdf':
        return { name: 'document-text', bg: colors.errorLight, color: colors.filePdf };
      case 'document':
        return { name: 'document', bg: colors.infoLight, color: colors.fileDocument };
      case 'spreadsheet':
        return { name: 'grid', bg: colors.successLight, color: colors.fileSpreadsheet };
      case 'archive':
        return { name: 'archive', bg: colors.surface, color: colors.fileArchive };
      case 'image':
        return { name: 'image', bg: colors.warningLight, color: colors.fileImage };
      case 'code':
        return { name: 'code-slash', bg: colors.primaryLight, color: colors.primary };
      default:
        return { name: 'document-outline', bg: colors.surface, color: colors.textSecondary };
    }
  })();

  return (
    <SpringPressable
      scaleTo={0.985}
      style={[styles.container, { borderBottomColor: colors.divider }]}
      onPress={onPress}
    >
      <View style={[styles.iconContainer, { backgroundColor: icon.bg }]}>
        <Ionicons name={icon.name as any} size={20} color={icon.color} />
      </View>
      <View style={styles.content}>
        <Text style={[styles.name, { color: colors.textPrimary }]} numberOfLines={1}>
          {file.name}
        </Text>
        <Text style={[styles.meta, { color: colors.textSecondary }, typography.tabular]} numberOfLines={1}>
          {file.type === 'folder' ? 'Folder' : file.size || file.source}
          {file.modifiedRelative ? ` · ${file.modifiedRelative}` : ''}
        </Text>
      </View>
      {file.type !== 'folder' && (
        <SpringPressable onPress={onMore} style={styles.moreButton} hitSlop={10} scaleTo={0.85}>
          <Ionicons name="ellipsis-horizontal" size={18} color={colors.textTertiary} />
        </SpringPressable>
      )}
    </SpringPressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    minHeight: 60,
    gap: spacing.md,
    borderBottomWidth: 1,
  },
  iconContainer: {
    width: 42,
    height: 42,
    borderRadius: borderRadius.md,
    justifyContent: 'center',
    alignItems: 'center',
  },
  content: {
    flex: 1,
  },
  name: {
    ...typography.bodyMedium,
  },
  meta: {
    ...typography.caption,
    marginTop: 2,
  },
  moreButton: {
    width: 40,
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
