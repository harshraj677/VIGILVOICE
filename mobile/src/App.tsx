import { PublicSans_400Regular } from "@expo-google-fonts/public-sans/400Regular";
import { PublicSans_600SemiBold } from "@expo-google-fonts/public-sans/600SemiBold";
import { useFonts } from "expo-font";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";
// Metro puts one of the two in this file's place: see metro.config.js. So the calling
// app does not even contain the officer's screens.
import { Main } from "@/main";

export function App() {
  const [loaded, failed] = useFonts({ PublicSans_400Regular, PublicSans_600SemiBold });
  if (!loaded && !failed) return null;
  return <SafeAreaProvider><StatusBar style="light" /><Main /></SafeAreaProvider>;
}
