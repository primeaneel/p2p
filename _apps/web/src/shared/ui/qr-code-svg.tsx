"use client";

import * as React from "react";

import { generateQrMatrix } from "@/shared/lib/qr";

export interface QrCodeSvgProps {
  value: string;
  size?: number;
  className?: string;
}

/** Render a deterministic QR matrix SVG on a high-contrast white quiet zone. */
export function QrCodeSvg({ value, size = 180, className }: QrCodeSvgProps) {
  const matrix = React.useMemo(() => generateQrMatrix(value), [value]);
  const count = matrix.length;
  const quiet = 2;
  const viewBoxSize = count + quiet * 2;

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${viewBoxSize} ${viewBoxSize}`}
      role="img"
      aria-label="QR Code"
      className={className}
    >
      <rect width={viewBoxSize} height={viewBoxSize} rx={1} fill="#ffffff" />
      {matrix.map((row, y) =>
        row.map((cell, x) =>
          cell ? (
            <rect
              key={`${x}-${y}`}
              x={x + quiet}
              y={y + quiet}
              width={1}
              height={1}
              fill="#09090b"
            />
          ) : null,
        ),
      )}
    </svg>
  );
}
