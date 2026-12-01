import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "../../lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl text-sm font-medium transition-all disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4 shrink-0 [&_svg]:shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-ring/60 cursor-pointer",
  {
    variants: {
      variant: {
        default:
          "bg-white/[0.06] border border-white/20 text-foreground backdrop-blur-md shadow-[inset_0_1px_1px_rgba(255,255,255,0.16)] hover:bg-white/[0.12] active:scale-[0.99]",
        destructive:
          "bg-red-500/15 border border-red-500/35 text-red-500 backdrop-blur-md hover:bg-red-500/25 active:scale-[0.99]",
        outline:
          "border border-white/15 bg-transparent text-foreground hover:bg-white/[0.06] backdrop-blur-md",
        secondary:
          "bg-white/[0.04] border border-white/15 text-foreground backdrop-blur-md shadow-[inset_0_1px_1px_rgba(255,255,255,0.1)] hover:bg-white/[0.09] active:scale-[0.99]",
        ghost: "hover:bg-white/[0.06] text-foreground/75 hover:text-foreground",
        link: "text-primary underline-offset-4 hover:underline",
        glass:
          "bg-white/[0.04] border border-white/15 text-foreground backdrop-blur-md shadow-[inset_0_1px_1px_rgba(255,255,255,0.1)] hover:bg-white/[0.1] active:scale-[0.99]",
      },
      size: {
        default: "h-11 px-5 py-2.5",
        sm: "h-9 rounded-xl px-4 text-xs",
        lg: "h-12 rounded-2xl px-7 text-base",
        icon: "size-10",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />
    );
  },
);
Button.displayName = "Button";

export { Button, buttonVariants };
