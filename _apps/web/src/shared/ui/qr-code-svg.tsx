"use client";

import * as React from "react";

import { generateQrMatrix } from "@/shared/lib/qr";

interface QrCodeSvgProps {
  value: string;
  size?: number;
  className?: string;
}

export function QrCodeSvg({ value, size = 180, className }: QrCodeSvgProps) {
  const matrix = React.useMemo(() => {
    try {
      return generateQrMatrix(value);
    } catch {
      return null;
    }
  }, [value]);

  if (!matrix) {
    return null;
  }

  const modules = matrix.length;
  const quietZone = 2;
  const total = modules + quietZone * 2;

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${total} ${total}`}
      role="img"
      aria-label="QR Code"
      className={className}
      shapeRendering="crispEdges"
    >
      <rect width={total} height={total} fill="#ffffff" rx={1} />
      {matrix.map((row, r) =>
        row.map((cell, c) =>
          cell ? (
            <rect
              key={`${r}-${c}`}
              x={c + quietZone}
              y={r + quietZone}
              width={1}
              height={1}
              fill="#0f172a"
            />
          ) : null,
        ),
      )}
    </svg>
  );
}
