import { type ReactNode, useEffect, useRef } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, type TextInputProps, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import Svg, { Path } from "react-native-svg";
import { demo, production } from "@/config";
import { color, font } from "@/theme";

/** The dashboard's mark: a shield holding a voice trace. */
export function Emblem({ size = 32 }: { size?: number }) {
  return (
    <Svg viewBox="0 0 40 44" width={size} height={size * 1.1} fill="none">
      <Path d="M20 2 36 7v14c0 10.5-6.8 17.2-16 21C10.8 38.2 4 31.5 4 21V7z" fill={color.primary} stroke={color.gold} strokeWidth={2} strokeLinejoin="round" />
      <Path d="M11 20v4M15.500 16v12M20 11.500v21M24.500 16v12M29 20v4" stroke="#fff" strokeWidth={2.2} strokeLinecap="round" />
    </Svg>
  );
}

const ICONS = {
  phone: "M22 16.9v3a2 2 0 0 1-2.200 2 19.800 19.800 0 0 1-8.600-3.100 19.500 19.500 0 0 1-6-6A19.800 19.800 0 0 1 2.100 4.200 2 2 0 0 1 4.100 2h3a2 2 0 0 1 2 1.700c.1 1 .4 1.900.7 2.800a2 2 0 0 1-.5 2.100L8.100 9.900a16 16 0 0 0 6 6l1.300-1.300a2 2 0 0 1 2.100-.4c.9.3 1.800.6 2.800.7a2 2 0 0 1 1.700 2z",
  mic: "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3",
  micOff: "M2 2l20 20M18.900 13.200A7 7 0 0 0 19 12v-2M5 10v2a7 7 0 0 0 12 5M15 9.300V5a3 3 0 0 0-5.700-1.300M9 9v3a3 3 0 0 0 5.100 2.100M12 19v3",
  speaker: "M11 5 6 9H2v6h4l5 4zM15.500 8.500a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14",
  help: "M12 9v4M12 17h.01M10.300 3.900 1.800 18a2 2 0 0 0 1.700 3h17a2 2 0 0 0 1.700-3L13.700 3.900a2 2 0 0 0-3.400 0z",
  person: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  lock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
  back: "M19 12H5M12 19l-7-7 7-7",
  check: "M20 6 9 17l-5-5",
} as const;
export type IconName = keyof typeof ICONS;
export function Icon({ name, size = 24, tint = color.ink }: { name: IconName; size?: number; tint?: string }) {
  return <Svg viewBox="0 0 24 24" width={size} height={size} fill="none"><Path d={ICONS[name]} stroke={tint} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" /></Svg>;
}

type Look = "title" | "heading" | "text" | "small" | "big";
export function T({ look = "text", tint, center, children, ...rest }: { look?: Look; tint?: string; center?: boolean; children: ReactNode; role?: "heading" | "status" | "alert"; testID?: string }) {
  const { role, ...other } = rest;
  return (
    <Text {...other} role={role} accessibilityLiveRegion={role === "alert" ? "assertive" : role === "status" ? "polite" : undefined}
      style={[styles[look], tint ? { color: tint } : null, center ? { textAlign: "center" } : null]}>{children}</Text>
  );
}

export function Screen({ title, right, children, footer }: { title: string; right?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <SafeAreaView style={styles.page}>
      <View style={styles.top}>
        <Emblem />
        <View style={{ flex: 1 }}><Text role="heading" style={styles.topText}>{title}</Text></View>
        {right}
      </View>
      {demo ? <Text style={styles.demo}>DEMONSTRATION. Invented data. No call is made and nothing is monitored.</Text>
        : production ? null : <Text style={styles.demo}>TEST SYSTEM. Invented people and acted speech only.</Text>}
      <ScrollView style={{ flex: 1, backgroundColor: color.background }} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        {children}
      </ScrollView>
      {footer ? <View style={styles.footer}>{footer}</View> : null}
    </SafeAreaView>
  );
}

type Kind = "main" | "plain" | "danger" | "help" | "bar";
export function Button({ label, onPress, kind = "main", icon, disabled, busy, selected, grow }: {
  label: string; onPress: () => void; kind?: Kind; icon?: IconName; disabled?: boolean; busy?: boolean; selected?: boolean; grow?: boolean;
}) {
  const off = disabled || busy;
  const [back, ink, edge] = off && kind !== "bar" ? [color.tint, color.soft, color.line] : {
    main: [color.primary, "#fff", color.primary], plain: selected ? [color.tint, color.primary, color.primary] : [color.card, color.primary, color.edge],
    danger: [color.red, "#fff", color.red], help: [color.goldSoft, color.goldInk, color.gold], bar: ["transparent", "#fff", color.navyLine],
  }[kind] as [string, string, string];
  return (
    <Pressable role="button" aria-disabled={!!off} aria-selected={selected} disabled={!!off} onPress={onPress}
      style={({ pressed }) => [styles.button, kind === "bar" && styles.barButton, { backgroundColor: back, borderColor: edge, opacity: pressed ? 0.8 : 1 }, grow && { flex: 1 }]}>
      {busy ? <ActivityIndicator color={ink} /> : icon ? <Icon name={icon} tint={ink} /> : null}
      <Text style={[styles.buttonText, kind === "bar" && { fontSize: 15 }, { color: ink }]}>{label}</Text>
    </Pressable>
  );
}

export type Tone = "info" | "good" | "warn" | "bad";
const TONES: Record<Tone, [string, string, string]> = {
  info: [color.tint, color.primary, color.primary], good: [color.goodSoft, color.good, color.good],
  warn: [color.goldSoft, color.goldInk, color.gold], bad: [color.redSoft, color.red, color.red],
};
export function Notice({ tone = "info", children, urgent, testID }: { tone?: Tone; children: string; urgent?: boolean; testID?: string }) {
  const [back, ink, edge] = TONES[tone];
  return (
    <View style={[styles.notice, { backgroundColor: back, borderColor: edge }]}>
      <T testID={testID} tint={ink} role={urgent ? "alert" : "status"}>{children}</T>
    </View>
  );
}
export const Card = ({ children }: { children: ReactNode }) => <View style={styles.card}>{children}</View>;
export const Row = ({ children }: { children: ReactNode }) => <View style={styles.row}>{children}</View>;

export function Field({ label, ...rest }: { label: string } & TextInputProps) {
  return (
    <View style={{ gap: 6 }}>
      <Text style={styles.label}>{label}</Text>
      <TextInput aria-label={label} autoCapitalize="none" autoCorrect={false} autoComplete="off" importantForAutofill="no" style={styles.input} {...rest} />
    </View>
  );
}

export function Loading({ children }: { children: string }) {
  return <View style={{ padding: 24, gap: 12, alignItems: "center" }}><ActivityIndicator color={color.primary} size="large" /><T role="status" center>{children}</T></View>;
}

export function Ask({ open, title, children, yes, no, danger, onYes, onNo }: {
  open: boolean; title: string; children: string; yes?: string; no: string; danger?: boolean; onYes?: () => void; onNo: () => void;
}) {
  return (
    <Modal transparent visible={open} animationType="none" onRequestClose={onNo}>
      <View style={styles.shade}>
        <View style={styles.dialog} role="dialog" aria-label={title} aria-modal>
          <T look="heading" role="heading">{title}</T>
          <T>{children}</T>
          {yes && onYes ? <Button label={yes} kind={danger ? "danger" : "main"} onPress={onYes} /> : null}
          <Button label={no} kind="plain" onPress={onNo} />
        </View>
      </View>
    </Modal>
  );
}

/** Calls f every `ms` while mounted. The newest f is used. */
export function useEvery(ms: number, f: () => void) {
  const latest = useRef(f);
  useEffect(() => { latest.current = f; });
  useEffect(() => {
    const timer = setInterval(() => latest.current(), ms);
    return () => clearInterval(timer);
  }, [ms]);
}
export const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.max(0, seconds % 60)).padStart(2, "0")}`;

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: color.navy },
  top: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 10, minHeight: 60, borderBottomWidth: 3, borderBottomColor: color.gold },
  topText: { color: "#fff", fontFamily: font.bold, fontSize: 19 },
  demo: { backgroundColor: color.goldSoft, color: color.goldInk, fontFamily: font.bold, fontSize: 14, textAlign: "center", paddingVertical: 6, paddingHorizontal: 12 },
  body: { padding: 16, gap: 16, width: "100%", maxWidth: 640, alignSelf: "center", flexGrow: 1 },
  footer: { backgroundColor: color.card, borderTopWidth: 1, borderTopColor: color.line, padding: 12, gap: 10 },
  title: { fontFamily: font.bold, fontSize: 26, lineHeight: 36, color: color.ink },
  heading: { fontFamily: font.bold, fontSize: 20, lineHeight: 30, color: color.ink },
  text: { fontFamily: font.regular, fontSize: 18, lineHeight: 28, color: color.ink },
  small: { fontFamily: font.regular, fontSize: 15, lineHeight: 23, color: color.soft },
  big: { fontFamily: font.bold, fontSize: 44, lineHeight: 56, color: color.ink, fontVariant: ["tabular-nums"] },
  label: { fontFamily: font.bold, fontSize: 16, color: color.ink },
  input: { minHeight: 56, borderWidth: 1, borderColor: color.edge, borderRadius: 8, backgroundColor: color.card, paddingHorizontal: 14, fontSize: 22, fontFamily: font.regular, color: color.ink },
  button: { minHeight: 60, borderRadius: 8, borderWidth: 1, paddingHorizontal: 16, paddingVertical: 10, flexDirection: "row", gap: 10, alignItems: "center", justifyContent: "center" },
  barButton: { minHeight: 48, paddingHorizontal: 12 },
  buttonText: { fontFamily: font.bold, fontSize: 18, textAlign: "center", flexShrink: 1 },
  notice: { borderLeftWidth: 4, borderRadius: 6, padding: 14 },
  card: { backgroundColor: color.card, borderWidth: 1, borderColor: color.line, borderRadius: 8, padding: 16, gap: 10 },
  row: { flexDirection: "row", gap: 10 },
  shade: { flex: 1, backgroundColor: "rgba(15,36,69,0.6)", justifyContent: "center", padding: 20 },
  dialog: { backgroundColor: color.card, borderRadius: 10, padding: 20, gap: 14, width: "100%", maxWidth: 440, alignSelf: "center" },
});
