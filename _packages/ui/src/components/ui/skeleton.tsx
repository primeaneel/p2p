import * as React from "react";

import { cn } from "../../lib/utils";

function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("animate-pulse rounded-xl bg-white/10 backdrop-blur-sm", className)}
      {...props}
    />
  );
}

export { Skeleton };
