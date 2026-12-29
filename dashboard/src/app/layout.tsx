import "@fontsource-variable/public-sans/index.css";
import "@fontsource-variable/noto-sans-kannada/index.css";
import "@fontsource-variable/noto-sans-devanagari/index.css";
import "./globals.css";
import type { Metadata } from "next";
import { Suspense } from "react";
import { Shell } from "@/components/shell";
import { LanguageProvider } from "@/lib/language";
import { SessionProvider } from "@/lib/session";

export const metadata: Metadata = {
  title: { default: "VIGILVOICE", template: "%s · VIGILVOICE" },
  description: "Officer dashboard for reviewing authorised prison calls",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <SessionProvider>
          <Suspense><LanguageProvider><Shell>{children}</Shell></LanguageProvider></Suspense>
        </SessionProvider>
      </body>
    </html>
  );
}
