"use client";

import * as React from "react";
import { useDebounceValue } from "usehooks-ts";

export function useDebouncedValue<T>(value: T, delayMs = 350): T {
  const [debounced] = useDebounceValue(value, delayMs);
  return debounced;
}

export function useThrottledCallback<TArgs extends unknown[]>(
  callback: (...args: TArgs) => void,
  intervalMs = 800,
): (...args: TArgs) => void {
  const lastCallRef = React.useRef<number>(0);
  const callbackRef = React.useRef(callback);

  React.useEffect(() => {
    callbackRef.current = callback;
  }, [callback]);

  return React.useCallback(
    (...args: TArgs) => {
      const now = Date.now();
      if (now - lastCallRef.current >= intervalMs) {
        lastCallRef.current = now;
        callbackRef.current(...args);
      }
    },
    [intervalMs],
  );
}
