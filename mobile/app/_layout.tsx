import { useFonts } from 'expo-font';
import { Stack, router, usePathname } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { StatusBar } from 'expo-status-bar';
import { LogBox } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import 'react-native-reanimated';

import { isConnected, request } from '../src/api/client';
import { sessionService } from '../src/api/session';
import {
  initNotifications,
  presentLocalNotification,
  startNotificationBridge,
  subscribeNotificationResponses,
} from '../src/services/notifications';
import { AppProvider, useAppState } from '../src/store/AppContext';
import { useTheme } from '../src/theme';

LogBox.ignoreLogs([
  'Cannot connect to Expo CLI',
  'Running application',
]);

export {
  ErrorBoundary,
} from 'expo-router';

export const unstable_settings = {
  initialRouteName: '(tabs)',
};

SplashScreen.preventAutoHideAsync();

function NotificationMonitor({ checked }: { checked: boolean }) {
  const pathname = usePathname();
  const { dispatch } = useAppState();
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!checked) return;
    const nowConnected = isConnected();
    if (nowConnected !== connected) {
      setConnected(nowConnected);
    }
  }, [checked, pathname, connected]);

  useEffect(() => {
    if (!connected) return;
    void initNotifications();

    const stopBridge = startNotificationBridge({
      onNotification: item => {
        void presentLocalNotification(item);
        if (item.type === 'approval_requested') {
          void request<{ approvals?: unknown[] }>('/api/approvals')
            .then(res => {
              if (Array.isArray(res.approvals)) {
                dispatch({ type: 'SET_APPROVAL_COUNT', payload: res.approvals.length });
              }
            })
            .catch(() => {});
        }
      },
    });

    const stopResponses = subscribeNotificationResponses(route => {
      router.push(route as never);
    });

    return () => {
      stopBridge();
      stopResponses();
    };
  }, [connected, dispatch]);

  return null;
}

export default function RootLayout() {
  const { isDark, colors } = useTheme();
  const [loaded, error] = useFonts({
    Inter: require('../assets/fonts/SpaceMono-Regular.ttf'),
  });

  const [checked, setChecked] = useState(false);
  const [paired, setPaired] = useState(false);

  useEffect(() => {
    sessionService.load().then(state => {
      setPaired(state.paired);
      setChecked(true);
    });
  }, []);

  useEffect(() => {
    if (loaded && checked && !paired) {
      router.replace('/connect');
    }
  }, [loaded, checked, paired]);

  useEffect(() => {
    if (error) throw error;
  }, [error]);

  useEffect(() => {
    if (loaded && checked) {
      SplashScreen.hideAsync();
    }
  }, [loaded, checked]);

  if (!loaded || !checked) {
    return null;
  }

  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: colors.background }}>
      <AppProvider>
        <NotificationMonitor checked={checked} />
        <StatusBar style={isDark ? 'light' : 'dark'} />
        <Stack
          screenOptions={{
            headerStyle: { backgroundColor: colors.background },
            headerTintColor: colors.textPrimary,
            headerTitleStyle: { fontWeight: '600', fontSize: 17 },
            headerShadowVisible: false,
            contentStyle: { backgroundColor: colors.background },
            animation: 'slide_from_right',
          }}
        >
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen
            name="connect"
            options={{
              headerShown: false,
              gestureEnabled: false,
              animation: 'fade',
            }}
          />
          <Stack.Screen
            name="remote"
            options={{
              headerShown: false,
              presentation: 'card',
            }}
          />
          <Stack.Screen
            name="task/[id]"
            options={{
              title: 'Task Details',
              presentation: 'card',
            }}
          />
          <Stack.Screen name="devices" options={{ headerShown: false, presentation: 'card' }} />
          <Stack.Screen name="security" options={{ title: 'Your Security', presentation: 'card' }} />
          <Stack.Screen name="approvals" options={{ headerShown: false, presentation: 'card' }} />
          <Stack.Screen name="away" options={{ headerShown: false, presentation: 'card' }} />
          <Stack.Screen name="google" options={{ headerShown: false, presentation: 'card' }} />
        </Stack>
      </AppProvider>
    </GestureHandlerRootView>
  );
}
