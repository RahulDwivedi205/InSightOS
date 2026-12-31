import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useQuery } from "@/lib/use-query";

/** A promise the test settles by hand, to control which response arrives first. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (err: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("useQuery", () => {
  it("loads data for a key", async () => {
    const load = vi.fn(async () => "hello");
    const { result } = renderHook(() => useQuery("k1", load));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe("hello"));
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("loads nothing for a null key", () => {
    const load = vi.fn(async () => "never");
    const { result } = renderHook(() => useQuery(null, load));
    expect(load).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ data: null, error: null, loading: false });
  });

  it("shows a failed load's message", async () => {
    const { result } = renderHook(() =>
      useQuery("k1", async () => {
        throw new Error("Store not found");
      })
    );
    await waitFor(() => expect(result.current.error).toBe("Store not found"));
    expect(result.current.data).toBeNull();
  });

  it("a slow stale response can't overwrite a newer one", async () => {
    const slow = deferred<string>();
    const fast = deferred<string>();
    const responses: Record<string, Promise<string>> = { old: slow.promise, new: fast.promise };
    const signals: AbortSignal[] = [];
    const { result, rerender } = renderHook(
      ({ k }) =>
        useQuery(k, (signal) => {
          signals.push(signal);
          return responses[k];
        }),
      { initialProps: { k: "old" } }
    );

    rerender({ k: "new" });
    expect(signals[0].aborted).toBe(true);

    await act(async () => fast.resolve("new data"));
    expect(result.current.data).toBe("new data");

    await act(async () => slow.resolve("stale data"));
    expect(result.current.data).toBe("new data");
    expect(result.current.loading).toBe(false);
  });

  it("hides the old key's data on a key change unless keepPrevious is set", async () => {
    const pending = deferred<string>();
    const load = (k: string) => () => (k === "a" ? Promise.resolve("A") : pending.promise);

    const plain = renderHook(({ k }) => useQuery(k, load(k)), { initialProps: { k: "a" } });
    await waitFor(() => expect(plain.result.current.data).toBe("A"));
    plain.rerender({ k: "b" });
    expect(plain.result.current.data).toBeNull();

    const kept = renderHook(({ k }) => useQuery(k, load(k), { keepPrevious: true }), {
      initialProps: { k: "a" },
    });
    await waitFor(() => expect(kept.result.current.data).toBe("A"));
    kept.rerender({ k: "b" });
    expect(kept.result.current.data).toBe("A");
    expect(kept.result.current.loading).toBe(true);
  });

  it("reload fetches again and setData replaces the shown data", async () => {
    let n = 0;
    const { result } = renderHook(() => useQuery("k", async () => ++n));
    await waitFor(() => expect(result.current.data).toBe(1));

    await act(() => result.current.reload());
    expect(result.current.data).toBe(2);

    act(() => {
      result.current.setData(99);
    });
    expect(result.current.data).toBe(99);
  });

  it("keeps the last good data when a reload fails", async () => {
    let fail = false;
    const { result } = renderHook(() =>
      useQuery("k", async () => {
        if (fail) throw new Error("offline");
        return "good";
      })
    );
    await waitFor(() => expect(result.current.data).toBe("good"));
    fail = true;
    await act(() => result.current.reload());
    expect(result.current).toMatchObject({ data: "good", error: "offline" });
  });

  it("a failed load for a new key never shows the old key's data (keepPrevious or not)", async () => {
    const load = (k: string) => async () => {
      if (k === "b") throw new Error("Server error");
      return { section: k };
    };
    const { result, rerender } = renderHook(({ k }) => useQuery(k, load(k), { keepPrevious: true }), {
      initialProps: { k: "a" },
    });
    await waitFor(() => expect(result.current.data).toEqual({ section: "a" }));
    rerender({ k: "b" });
    await waitFor(() => expect(result.current.error).toBe("Server error"));
    expect(result.current.data).toBeNull();
  });

  it("keepPrevious can be limited to keys holding the same kind of data", async () => {
    const pending = deferred<string>();
    const load = (k: string) => () => (k.startsWith("rev") ? pending.promise : Promise.resolve(k));
    const same = (a: string, b: string) => a.split(":")[0] === b.split(":")[0];
    const { result, rerender } = renderHook(({ k }) => useQuery(k, load(k), { keepPrevious: same }), {
      initialProps: { k: "over:1" },
    });
    await waitFor(() => expect(result.current.data).toBe("over:1"));
    rerender({ k: "over:2" });
    await waitFor(() => expect(result.current.data).toBe("over:2"));
    rerender({ k: "rev:1" }); // another kind: not kept while loading
    expect(result.current.data).toBeNull();
    expect(result.current.loading).toBe(true);
  });
});
