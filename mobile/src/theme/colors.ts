export const lightColors = {
  // Warm daylight copper editorial surfaces
  background: '#FBF7F2',
  surface: '#F4ECE2',
  surfaceHover: '#EBE0D2',
  surfaceElevated: '#FFFFFF',

  // Primary copper brand palette
  primary: '#B86A1E',
  primaryLight: '#FFE7C9',
  primaryDark: '#874B10',
  primaryGlow: 'rgba(184, 106, 30, 0.24)',

  // Text inks
  textPrimary: '#201812',
  textSecondary: '#665445',
  textTertiary: '#998573',
  textInverse: '#FFFFFF',

  // Semantic states
  success: '#1E8762',
  successLight: '#E4F5EE',
  warning: '#D48317',
  warningLight: '#FDF1DC',
  error: '#C9422B',
  errorLight: '#FCEAE6',
  info: '#3E6FC7',
  infoLight: '#EAF0FC',

  // Borders & dividers
  border: '#E9DCCB',
  borderLight: '#F1E7D9',
  divider: '#EFE4D6',

  // Cards & surfaces
  card: '#FFFFFF',
  cardElevated: '#FFFFFF',

  // Bottom navigation bar
  tabBarBackground: 'rgba(255, 255, 255, 0.94)',
  tabBarBorder: '#E9DCCB',
  tabBarActive: '#B86A1E',
  tabBarInactive: '#8B7765',

  // Overlays
  overlay: 'rgba(22, 16, 11, 0.54)',
  overlayLight: 'rgba(32, 24, 18, 0.08)',

  // Specific UI
  progressTrack: '#EDE1D2',
  progressFill: '#B86A1E',
  notificationBadge: '#C9422B',
  avatarBackground: '#B86A1E',
  killSwitch: '#C9422B',

  // File type accents
  filePresentation: '#C9422B',
  filePdf: '#C9422B',
  fileDocument: '#3E6FC7',
  fileSpreadsheet: '#1E8762',
  fileArchive: '#665445',
  fileImage: '#D48317',
  fileFolder: '#B86A1E',
} as const;

export const darkColors = {
  background: '#0C0907',
  surface: '#16110D',
  surfaceHover: '#221B15',
  surfaceElevated: '#1C1611',

  primary: '#F39B45',
  primaryLight: '#3B2511',
  primaryDark: '#FFC384',
  primaryGlow: 'rgba(243, 155, 69, 0.28)',

  textPrimary: '#F7F1EA',
  textSecondary: '#B9A796',
  textTertiary: '#7E6D5F',
  textInverse: '#140E09',

  success: '#3CC992',
  successLight: '#133126',
  warning: '#F5AD42',
  warningLight: '#36260E',
  error: '#F06A54',
  errorLight: '#3B1813',
  info: '#6E9DF5',
  infoLight: '#17243D',

  border: '#2B221B',
  borderLight: '#211A14',
  divider: '#251D17',

  card: '#16110D',
  cardElevated: '#1F1813',

  tabBarBackground: 'rgba(22, 17, 13, 0.94)',
  tabBarBorder: '#2D231B',
  tabBarActive: '#F39B45',
  tabBarInactive: '#8F7E6F',

  overlay: 'rgba(0, 0, 0, 0.72)',
  overlayLight: 'rgba(247, 241, 234, 0.08)',

  progressTrack: '#2B221B',
  progressFill: '#F39B45',
  notificationBadge: '#F06A54',
  avatarBackground: '#F39B45',
  killSwitch: '#E34E36',

  filePresentation: '#F06A54',
  filePdf: '#F06A54',
  fileDocument: '#6E9DF5',
  fileSpreadsheet: '#3CC992',
  fileArchive: '#B9A796',
  fileImage: '#F5AD42',
  fileFolder: '#F39B45',
} as const;

export type ThemeColors = { [K in keyof typeof lightColors]: string };
export const colors: ThemeColors = lightColors;
export type ColorToken = keyof ThemeColors;
