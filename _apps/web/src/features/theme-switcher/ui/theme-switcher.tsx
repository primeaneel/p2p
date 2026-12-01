"use client";

import { Moon, Sun } from "lucide-react";

import { useTheme } from "@/app/providers";

export function ThemeSwitcher() {
  const { theme, toggleTheme } = useTheme();
  const isLight = theme === "light";

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={isLight ? "Switch to dark theme" : "Switch to light theme"}
      title={isLight ? "Dark theme" : "Light theme"}
      className="inline-flex size-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.03] text-white/70 transition-colors hover:bg-white/[0.08] hover:text-white cursor-pointer"
    >
      {isLight ? <Moon className="size-4 text-slate-700" /> : <Sun className="size-4" />}
    </button>
  );
}
