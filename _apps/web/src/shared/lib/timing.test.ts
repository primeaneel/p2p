import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useDebouncedValue, useThrottledCallback } from "./timing";

describe("useDebouncedValue and useThrottledCallback", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("debounces rapid value changes", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ val }) => useDebouncedValue(val, 300), {
      initialProps: { val: "a" },
    });

    expect(result.current).toBe("a");
    rerender({ val: "ab" });
    rerender({ val: "abc" });
    expect(result.current).toBe("a");

    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current).toBe("abc");
  });

  it("throttles repeated callback invocations within interval", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-01T12:00:00.000Z"));
    const spy = vi.fn();

    const { result } = renderHook(() => useThrottledCallback(spy, 1000));

    result.current("first");
    result.current("ignored");
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith("first");

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    result.current("second");
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy).toHaveBeenLastCalledWith("second");
  });
});
