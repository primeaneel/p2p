import type { Metadata } from "next";
import * as React from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: "Dashboard",
  description: "Client workspace",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className="h-full antialiased" suppressHydrationWarning>
      <body className="min-h-full flex flex-col font-sans">{children}</body>
    </html>
  );
}
