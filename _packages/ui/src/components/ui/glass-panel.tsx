"use client";

import LiquidGlass from "liquid-glass-react";
import * as React from "react";

import { cn } from "../../lib/utils";

const emptySubscribe = () => () => {};

export interface GlassPanelProps extends React.HTMLAttributes<HTMLDivElement> {
  displacementScale?: number;
  blurAmount?: number;
  cornerRadius?: number;
  elasticity?: number;
  mode?: "standard" | "polar" | "prominent" | "shader";
}

export function GlassPanel({
  children,
  className,
  displacementScale = 48,
  blurAmount = 0.08,
  cornerRadius = 24,
  elasticity = 0.12,
  mode = "standard",
  ...props
}: GlassPanelProps) {
  const mounted = React.useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false,
  );

  if (!mounted) {
    return (
      <div className={cn("glass-surface rounded-3xl p-6", className)} {...props}>
        {children}
      </div>
    );
  }

  return (
    <div className={cn("relative", className)} {...props}>
      <LiquidGlass
        displacementScale={displacementScale}
        blurAmount={blurAmount}
        cornerRadius={cornerRadius}
        elasticity={elasticity}
        mode={mode}
        className="glass-surface rounded-3xl p-6"
      >
        {children}
      </LiquidGlass>
    </div>
  );
}
