// The only thing this app keeps: what the device itself was given when it was registered.
// Android puts it in the Keystore. A web page has no such place, so there it lasts only as
// long as the tab. No name, number, contact, token or word of a call is ever stored.
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";
import type { Device } from "@/api/device";

const KEY = "vigilvoice.device";
const web = Platform.OS === "web";
export const deviceStore = {
  async read(): Promise<Device | null> {
    try {
      const text = web ? sessionStorage.getItem(KEY) : await SecureStore.getItemAsync(KEY);
      return text ? (JSON.parse(text) as Device) : null;
    } catch {
      return null;
    }
  },
  async save(device: Device) {
    const text = JSON.stringify(device);
    if (web) sessionStorage.setItem(KEY, text);
    else await SecureStore.setItemAsync(KEY, text, { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY });
  },
  async clear() {
    if (web) sessionStorage.removeItem(KEY);
    else await SecureStore.deleteItemAsync(KEY);
  },
};
