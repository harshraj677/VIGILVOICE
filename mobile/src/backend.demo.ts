// DEMO DATA. See api/device.demo.ts.
import { DEMO, DemoDevice } from "@/api/device.demo";
import { DemoMedia } from "@/media/demo";

export const makeApi = () => new DemoDevice();
export const makeMedia = () => new DemoMedia();
export const hints = DEMO;
