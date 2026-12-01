import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "../../lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors",
  {
    variants: {
      variant: {
        default: "border-primary/40 bg-primary/20 text-primary",
        secondary: "border-white/15 bg-white/10 text-secondary-foreground",
        destructive: "border-red-500/40 bg-red-500/20 text-red-200",
        success: "border-emerald-400/40 bg-emerald-500/20 text-emerald-200",
        warning: "border-amber-400/40 bg-amber-500/20 text-amber-200",
        outline: "border-white/25 text-foreground",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>, VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <div className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { Badge, badgeVariants };
