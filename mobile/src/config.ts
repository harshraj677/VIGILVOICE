// EXPO_PUBLIC_ values are built into the app, so none of them may be a secret.
export const officerApp = process.env.EXPO_PUBLIC_APP === "officer";
export const production = process.env.EXPO_PUBLIC_STAGE === "production";
export const demo = process.env.EXPO_PUBLIC_BACKEND === "demo" && !production;
export const apiUrl = (process.env.EXPO_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
