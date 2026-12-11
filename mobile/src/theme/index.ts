import { useColorScheme } from 'react-native';
import { colors, darkColors, lightColors, ThemeColors } from './colors';
import { typography } from './typography';
import { spacing, borderRadius } from './spacing';
import { shadows } from './shadows';

export { colors, darkColors, lightColors, typography, spacing, borderRadius, shadows };
export type { ThemeColors };

export function useTheme(): { isDark: boolean; colors: ThemeColors } {
  const scheme = useColorScheme();
  const isDark = scheme === 'dark';
  return {
    isDark,
    colors: isDark ? darkColors : lightColors,
  };
}
