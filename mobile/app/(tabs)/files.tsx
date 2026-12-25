import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import Animated, { FadeInDown, LinearTransition } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';

import { FileActionsModal } from '../../src/components/FileActionsModal';
import { FileItemComponent } from '../../src/components/FileItem';
import { SpringPressable } from '../../src/components/SpringPressable';
import { filesService } from '../../src/services/files';
import { haptics } from '../../src/services/haptics';
import { jarvisService } from '../../src/services/jarvis';
import { FileItem } from '../../src/services/types';
import { borderRadius, spacing, typography, useTheme } from '../../src/theme';

export default function FilesScreen() {
  const { colors } = useTheme();
  const [searchQuery, setSearchQuery] = useState('');
  const [files, setFiles] = useState<FileItem[]>([]);
  const [folder, setFolder] = useState('');
  const [parent, setParent] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [selectedFile, setSelectedFile] = useState<FileItem | null>(null);
  const [modalVisible, setModalVisible] = useState(false);

  const loadFiles = useCallback(async () => {
    try {
      const listing = await filesService.list(folder);
      setFiles(listing.files);
      setParent(listing.parent);
      setProblem('');
    } catch (error) {
      setFiles([]);
      setParent('');
      setProblem(error instanceof Error ? error.message : 'Could not read your PC files.');
    }
  }, [folder]);

  useEffect(() => {
    loadFiles();
  }, [loadFiles]);

  const handleSearch = useCallback(async (query: string) => {
    setSearchQuery(query);
    if (!query.trim()) {
      loadFiles();
      return;
    }
    try {
      setFiles(await filesService.searchFiles(query));
      setProblem('');
    } catch (error) {
      setFiles([]);
      setProblem(error instanceof Error ? error.message : 'Could not search your files.');
    }
  }, [loadFiles]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadFiles();
    setRefreshing(false);
  };

  const handleFilePress = (file: FileItem) => {
    haptics.light();
    if (file.type === 'folder') {
      setSearchQuery('');
      setFolder(file.sourcePath ?? '');
      return;
    }
    setSelectedFile(file);
    setModalVisible(true);
  };

  const goUp = () => {
    haptics.light();
    setSearchQuery('');
    setFolder(parent);
  };

  const handleUpload = async () => {
    setBusy(true);
    try {
      const saved = await filesService.uploadFromPhone(folder);
      if (saved) {
        haptics.success();
        Alert.alert('Sent to PC', `${saved.name} saved to ${folder || 'shared folders'}.`);
        await loadFiles();
      }
    } catch (error) {
      haptics.error();
      Alert.alert(
        'Upload failed',
        error instanceof Error ? error.message : 'Your PC refused the upload.',
      );
    } finally {
      setBusy(false);
    }
  };

  const handleFileAction = async (action: string, file: FileItem) => {
    setBusy(true);
    try {
      if (action === 'Open') {
        await filesService.openOnPhone(file);
      } else if (action === 'Download') {
        await filesService.download(file);
        haptics.success();
        Alert.alert('Saved to phone', `${file.name} copied from your PC.`);
      } else if (action === 'Delete') {
        await filesService.remove(file);
        haptics.warning();
        Alert.alert('Deleted', `${file.name} was deleted from your PC.`);
        await loadFiles();
      } else if (action.startsWith('Ask')) {
        await jarvisService.processCommand(`Tell me about the file ${file.sourcePath ?? file.name}`);
        haptics.success();
        Alert.alert('ALINA is on it', 'Check the Tasks tab for progress.');
      }
    } catch (error) {
      haptics.error();
      Alert.alert(action, error instanceof Error ? error.message : 'PC action failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]} edges={['top']}>
      <View style={styles.header}>
        <Text style={[styles.title, { color: colors.textPrimary }]}>Files</Text>
        <SpringPressable
          style={[styles.uploadButton, { backgroundColor: colors.primaryLight, borderColor: colors.border }]}
          onPress={handleUpload}
          disabled={busy}
        >
          {busy ? (
            <ActivityIndicator size="small" color={colors.primary} />
          ) : (
            <Ionicons name="cloud-upload-outline" size={19} color={colors.primary} />
          )}
          <Text style={[styles.uploadLabel, { color: colors.primaryDark }]}>Upload</Text>
        </SpringPressable>
      </View>

      <View style={[styles.searchContainer, { backgroundColor: colors.card, borderColor: colors.border }]}>
        <Ionicons name="search-outline" size={18} color={colors.textTertiary} />
        <TextInput
          style={[styles.searchInput, { color: colors.textPrimary }]}
          placeholder="Search shared PC files..."
          placeholderTextColor={colors.textTertiary}
          value={searchQuery}
          onChangeText={handleSearch}
          returnKeyType="search"
        />
        {searchQuery ? (
          <SpringPressable onPress={() => handleSearch('')} hitSlop={8}>
            <Ionicons name="close-circle" size={18} color={colors.textTertiary} />
          </SpringPressable>
        ) : null}
      </View>

      {folder && !searchQuery ? (
        <SpringPressable style={styles.crumb} onPress={goUp} disabled={!parent}>
          <Ionicons name="chevron-back" size={16} color={colors.primary} />
          <Text style={[styles.crumbText, { color: colors.primary }]} numberOfLines={1}>
            {folder}
          </Text>
        </SpringPressable>
      ) : null}

      {problem ? <Text style={[styles.problem, { color: colors.error }]}>{problem}</Text> : null}

      <Animated.FlatList
        data={files}
        keyExtractor={item => item.id}
        itemLayoutAnimation={LinearTransition.springify().damping(18)}
        renderItem={({ item, index }) => (
          <Animated.View entering={FadeInDown.delay(Math.min(index, 8) * 28).springify()}>
            <FileItemComponent
              file={item}
              onPress={() => handleFilePress(item)}
              onMore={() => handleFilePress(item)}
            />
          </Animated.View>
        )}
        refreshing={refreshing}
        onRefresh={handleRefresh}
        contentContainerStyle={styles.list}
        ListEmptyComponent={
          <View style={styles.empty}>
            <Ionicons name="folder-open-outline" size={48} color={colors.textTertiary} />
            <Text style={[styles.emptyText, { color: colors.textPrimary }]}>Nothing shared here</Text>
            <Text style={[styles.emptySubtext, { color: colors.textSecondary }]}>
              {searchQuery
                ? 'No file matches that name.'
                : 'Add folders to file_shares on your PC to browse them here.'}
            </Text>
          </View>
        }
      />

      <FileActionsModal
        file={selectedFile}
        visible={modalVisible}
        onClose={() => setModalVisible(false)}
        onAction={handleFileAction}
      />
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
    paddingTop: spacing.base,
    paddingBottom: spacing.sm,
  },
  title: { ...typography.titleLarge },
  uploadButton: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.md,
    minHeight: 38,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  uploadLabel: { ...typography.label },
  searchContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    marginHorizontal: spacing.lg,
    paddingHorizontal: spacing.md,
    minHeight: 46,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    gap: spacing.sm,
    marginBottom: spacing.xs,
  },
  searchInput: { ...typography.body, flex: 1, paddingVertical: 6 },
  crumb: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
  },
  crumbText: { ...typography.captionMedium, flex: 1 },
  problem: { ...typography.caption, paddingHorizontal: spacing.lg, paddingBottom: spacing.sm },
  list: { flexGrow: 1, paddingBottom: spacing['2xl'] },
  empty: { flex: 1, justifyContent: 'center', alignItems: 'center', paddingTop: 90, paddingHorizontal: spacing.xl, gap: 6 },
  emptyText: { ...typography.subtitle, marginTop: 8 },
  emptySubtext: { ...typography.caption, textAlign: 'center' },
});
