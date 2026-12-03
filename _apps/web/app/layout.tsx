import type { Metadata } from "next";
import * as React from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: "P2P",
  description: "P2P — Peer-to-Peer Processing Dashboard",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className="dark h-full antialiased" suppressHydrationWarning>
      <body className="min-h-full flex flex-col font-sans bg-background text-foreground">
        {children}
      </body>
    </html>
  );
}
