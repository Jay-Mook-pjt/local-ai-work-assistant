import type { Metadata } from "next";
import localFont from "next/font/local";
import { AppShell } from "@/components/layout/AppShell";
import { EnvBadge } from "@/components/layout/EnvBadge";
import { THEME_INIT_SCRIPT } from "@/components/layout/ThemeToggle";
import { Toaster, TooltipProvider } from "@/components/ui";
import "./globals.css";

// Pretendard Variable (OFL-1.1, see fonts/Pretendard-LICENSE.txt), served from this app: no font CDN on a closed network.
const pretendard = localFont({ src: "./fonts/PretendardVariable.woff2", variable: "--font-pretendard", weight: "45 920", display: "swap" });

export const metadata: Metadata = {
  title: { default: "AI SI Project Intelligence", template: "%s · SI Intelligence" },
  description: "PM·PL을 위한 로컬 AI 프로젝트 인텔리전스",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ko" className={`h-full ${pretendard.variable}`} suppressHydrationWarning>
      <head>
        {/* Applies the saved theme (and collapsed sidebar) before the first paint. A plain inline script: next/script
            "beforeInteractive" only queues it for the Next runtime, which runs after the page has been painted light. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-full">
        <TooltipProvider delayDuration={300}>
          <AppShell>{children}</AppShell>
        </TooltipProvider>
        <Toaster />
        <EnvBadge />
      </body>
    </html>
  );
}
