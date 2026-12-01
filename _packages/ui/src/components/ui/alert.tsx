import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "../../lib/utils";

const alertVariants = cva("relative w-full rounded-2xl border px-5 py-4 text-sm backdrop-blur-md", {
  variants: {
    variant: {
      default: "border-white/15 bg-white/5 text-foreground",
      destructive: "border-red-500/40 bg-red-500/15 text-red-100",
      success: "border-emerald-400/40 bg-emerald-500/15 text-emerald-100",
    },
  },
  defaultVariants: {
    variant: "default",
  },
});

const Alert = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement> & VariantProps<typeof alertVariants>
>(({ className, variant, ...props }, ref) => (
  <div ref={ref} role="alert" className={cn(alertVariants({ variant }), className)} {...props} />
));
Alert.displayName = "Alert";

export { Alert };
