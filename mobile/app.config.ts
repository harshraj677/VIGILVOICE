import type { ExpoConfig } from "expo/config";

// Two separate apps from one codebase. The calling app contains no officer sign-in.
const officer = process.env.EXPO_PUBLIC_APP === "officer";
const production = process.env.EXPO_PUBLIC_STAGE === "production";
const url = process.env.EXPO_PUBLIC_API_URL ?? "";

if (production && process.env.EXPO_PUBLIC_BACKEND === "demo")
  throw new Error("Demo data cannot be built for production.");
if (production && !url.startsWith("https://"))
  throw new Error("A production build needs EXPO_PUBLIC_API_URL with https://");

const config: ExpoConfig = {
  name: officer ? "VIGILVOICE Officer" : "VIGILVOICE Calls",
  slug: officer ? "vigilvoice-officer" : "vigilvoice-calls",
  version: "0.1.0",
  orientation: "portrait",
  icon: "./assets/icon.png",
  userInterfaceStyle: "light",
  platforms: ["android", "web"],
  android: {
    package: officer ? "in.vigilvoice.officer" : "in.vigilvoice.calls",
    allowBackup: false,
    permissions: officer ? [] : ["RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS"],
    // Libraries ask for these. Neither app may have them.
    blockedPermissions: [
      "CAMERA", "SYSTEM_ALERT_WINDOW", "READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE",
      "FOREGROUND_SERVICE", "FOREGROUND_SERVICE_MEDIA_PROJECTION", "BLUETOOTH", "BLUETOOTH_ADMIN", "BLUETOOTH_CONNECT",
      ...(officer ? ["RECORD_AUDIO"] : []),
    ].map((p) => `android.permission.${p}`),
  },
  web: { bundler: "metro", output: "single", name: officer ? "VIGILVOICE Officer" : "VIGILVOICE Calls" },
  plugins: [
    // Unencrypted http is for an emulator or a USB test phone only.
    ["expo-build-properties", { android: { usesCleartextTraffic: !production, minSdkVersion: 26 } }],
    ["expo-secure-store", { configureAndroidBackup: true }],
    ...(officer ? [] : [["@livekit/react-native-expo-plugin", { android: { audioType: "communication" } }] as [string, object]]),
  ],
};
export default config;
