import type { Metadata, Viewport } from "next";
import { IBM_Plex_Mono } from "next/font/google";
import localFont from "next/font/local";
import { RegisterSW } from "@/components/RegisterSW";
import { CoachDraftProvider } from "@/components/DailyCoach";
import { AppGate } from "@/components/AppGate";
import "./globals.css";
import "./media.css";
import "./theme.css";
import "./design-system.css";
import "./lab.css";
import "./activity.css";
import "./screens.css";
import "./insights.css";
import "./polish.css";
import "./disclosure.css";
import "./topbar.css";
import "./daybreak.css";
import "./field.css";
import "./scenery.css";
import "./clean.css";
import { ThemeProvider } from "@/components/ThemeProvider";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

const display = localFont({
  src: [
    { path: "../fonts/barlow-semi-condensed-500.woff2", weight: "500", style: "normal" },
    { path: "../fonts/barlow-semi-condensed-600.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-display",
  display: "swap",
});

const sans = localFont({
  src: [
    { path: "../fonts/ibm-plex-sans-400.woff2", weight: "400", style: "normal" },
    { path: "../fonts/ibm-plex-sans-500.woff2", weight: "500", style: "normal" },
  ],
  variable: "--font-sans",
  display: "swap",
});

const mono = IBM_Plex_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  weight: ["400", "500"],
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#0f0f10",
};

export const metadata: Metadata = {
  title: { default: "Training Lab", template: "%s · Training Lab" },
  description: "Your private training, recovery and race-planning dashboard.",
  applicationName: "Training Lab",
  appleWebApp: {
    capable: true,
    title: "Training Lab",
    statusBarStyle: "black-translucent",
  },
  formatDetection: { telephone: false },
  manifest: "/manifest.webmanifest",
  // Saved copies of the app look for a new icon only when its address changes, so
  // raise ?v= here and in manifest.webmanifest whenever the drawing changes.
  icons: {
    icon: [
      { url: "/favicon.ico?v=2", sizes: "48x48", type: "image/x-icon" },
      { url: "/icon.svg?v=2", sizes: "any", type: "image/svg+xml" },
      { url: "/icons/icon-192.png?v=2", sizes: "192x192", type: "image/png" },
      { url: "/icons/icon-512.png?v=2", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/icons/apple-touch-icon.png?v=2", sizes: "180x180", type: "image/png" }],
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${display.variable} ${sans.variable} ${mono.variable}`}>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} /></head>
      <body>
        <ThemeProvider>
        <RegisterSW />
        <AppGate><CoachDraftProvider>{children}</CoachDraftProvider></AppGate>
        </ThemeProvider>
      </body>
    </html>
  );
}
