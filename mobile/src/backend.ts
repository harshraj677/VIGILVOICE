// The real service. In a demo build, metro.config.js puts backend.demo.ts in this file's place.
import { RealDevice, type DeviceApi } from "@/api/device";
import { apiUrl } from "@/config";
import { LiveKitMedia } from "@/media/livekit";
import { setUp } from "@/media/platform";
import type { Media } from "@/media/types";

export const makeApi = (): DeviceApi => new RealDevice(apiUrl);
export const makeMedia = (): Media => { setUp(); return new LiveKitMedia(); };
/** What to type in a demonstration. Nothing in the real app. */
export const hints: { code: string; prisonerNo: string; pin: string } | null = null;
