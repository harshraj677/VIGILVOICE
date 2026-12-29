const path = require("node:path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);
const officer = process.env.EXPO_PUBLIC_APP === "officer";
const demo = process.env.EXPO_PUBLIC_BACKEND === "demo";
// Left out of the build altogether, not only hidden: officer screens in the calling app,
// and demo data in the real one.
const swap = {
  ...(officer ? { "@/main": "src/main.officer.ts" } : {}),
  ...(demo ? { "@/backend": "src/backend.demo.ts" } : {}),
};
config.resolver.resolveRequest = (context, name, platform) =>
  context.resolveRequest(context, swap[name] ? path.join(__dirname, swap[name]) : name, platform);
// Settings are written into the compiled files, so builds with other settings share no cache.
config.cacheVersion = ["APP", "BACKEND", "STAGE", "API_URL"].map((k) => process.env[`EXPO_PUBLIC_${k}`] ?? "").join("|");
module.exports = config;
