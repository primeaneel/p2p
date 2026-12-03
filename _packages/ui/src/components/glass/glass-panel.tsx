import * as React from "react";

import { cn } from "../../lib/glass-cn";
import { glassVariants, type GlassVariantProps } from "../../lib/glass-variants";

export interface GlassPanelProps extends React.HTMLAttributes<HTMLDivElement>, GlassVariantProps {}

export function GlassPanel({
  children,
  className,
  variant = "material",
  intensity = "default",
  ...props
}: GlassPanelProps) {
  return (
    <div
      data-slot="glass-panel"
      className={cn(glassVariants({ variant, intensity }), "rounded-surface p-6", className)}
      {...props}
    >
      {children}
    </div>
  );
}
