import { StrictMode } from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, act } from "@testing-library/react";
import { useFeedImpressions } from "../hooks/useFeedImpressions";
import * as apiModule from "../services/api";

function setupIntersectionObserverMock() {
  const instances = [];
  class MockIntersectionObserver {
    constructor(callback, options) {
      this.callback = callback;
      this.options = options;
      this.observed = new Set();
      this.disconnected = false;
      instances.push(this);
    }
    observe = vi.fn((el) => {
      this.observed.add(el);
    });
    unobserve = vi.fn((el) => {
      this.observed.delete(el);
    });
    disconnect = vi.fn(() => {
      this.disconnected = true;
      this.observed.clear();
    });
    trigger(entries) {
      this.callback(entries, this);
    }
  }
  window.IntersectionObserver = MockIntersectionObserver;
  globalThis.IntersectionObserver = MockIntersectionObserver;
  return instances;
}

function Harness({ enabled, source = "for_you", items = [{ id: "p-1", reason: "recommended", position: 0 }] }) {
  const { getImpressionRef } = useFeedImpressions({ enabled, source });
  return (
    <div>
      {items.map((item) => (
        <div
          key={item.id}
          data-testid={`card-${item.id}`}
          ref={getImpressionRef({
            postId: item.id,
            reason: item.reason,
            position: item.position,
          })}
        />
      ))}
    </div>
  );
}

describe("hooks/useFeedImpressions (S3)", () => {
  let observers;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.restoreAllMocks();
    observers = setupIntersectionObserverMock();
    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
    document.cookie = "csrftoken=csrf_abc_123; path=/";
  });

  afterEach(() => {
    vi.useRealTimers();
    document.cookie = "csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;";
  });

  it("1. Só qualifica após intersection >= 0.5 e 1s contínuo; cancela ao sair antes de 1s", async () => {
    const recSpy = vi.spyOn(apiModule, "recordFeedImpressions").mockResolvedValue({ recorded: 1 });
    const { getByTestId } = render(<Harness enabled={true} />);
    const obs = observers[0];
    expect(obs.options.threshold).toBe(0.5);

    const card = getByTestId("card-p-1");

    // Ratio < 0.5 não dispara timer
    act(() => {
      obs.trigger([{ target: card, isIntersecting: true, intersectionRatio: 0.3 }]);
      vi.advanceTimersByTime(2000);
    });
    expect(recSpy).not.toHaveBeenCalled();

    // Entra com >= 0.5 mas sai aos 600ms -> cancelado
    act(() => {
      obs.trigger([{ target: card, isIntersecting: true, intersectionRatio: 0.6 }]);
      vi.advanceTimersByTime(600);
      obs.trigger([{ target: card, isIntersecting: false, intersectionRatio: 0.0 }]);
      vi.advanceTimersByTime(1500);
    });
    expect(recSpy).not.toHaveBeenCalled();

    // Entra com >= 0.5 e permanece >= 1000ms + debounce 800ms -> envia payload completo
    act(() => {
      obs.trigger([{ target: card, isIntersecting: true, intersectionRatio: 0.8 }]);
      vi.advanceTimersByTime(1000);
    });
    await act(async () => {
      vi.advanceTimersByTime(800);
    });

    expect(recSpy).toHaveBeenCalledTimes(1);
    expect(recSpy).toHaveBeenCalledWith([
      {
        post_id: "p-1",
        source: "for_you",
        reason: "recommended",
        position: 0,
        qualified: true,
      },
    ]);
  });

  it("2. FD1 fail-closed: com enabled=false ou undefined não observa nem envia impressões", async () => {
    const recSpy = vi.spyOn(apiModule, "recordFeedImpressions").mockResolvedValue({ recorded: 0 });
    const { rerender } = render(<Harness enabled={undefined} source="following" />);
    expect(observers).toHaveLength(0);

    rerender(<Harness enabled={false} source="for_you" />);
    expect(observers).toHaveLength(0);

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });
    expect(recSpy).not.toHaveBeenCalled();
  });

  it("3. Deduplica na sessão, preserva posição global e funciona sob React StrictMode sem vazar timers/observers", async () => {
    const recSpy = vi.spyOn(apiModule, "recordFeedImpressions").mockResolvedValue({ recorded: 2 });
    const items = [
      { id: "p-10", reason: "following", position: 20 },
      { id: "p-11", reason: "new_author", position: 21 },
    ];
    const { getByTestId, unmount } = render(
      <StrictMode>
        <Harness enabled={true} source="following" items={items} />
      </StrictMode>
    );

    // StrictMode montou, limpou e remontou: apenas o último observer permanece ativo
    const activeObs = observers[observers.length - 1];
    expect(observers[0].disconnect).toHaveBeenCalled();
    expect(activeObs.disconnected).toBe(false);

    const card10 = getByTestId("card-p-10");
    const card11 = getByTestId("card-p-11");

    act(() => {
      activeObs.trigger([
        { target: card10, isIntersecting: true, intersectionRatio: 0.7 },
        { target: card11, isIntersecting: true, intersectionRatio: 0.9 },
      ]);
      vi.advanceTimersByTime(1000);
      // Re-interseção do mesmo card não deve duplicar
      activeObs.trigger([{ target: card10, isIntersecting: false, intersectionRatio: 0 }]);
      activeObs.trigger([{ target: card10, isIntersecting: true, intersectionRatio: 1 }]);
      vi.advanceTimersByTime(1000);
    });

    await act(async () => {
      vi.advanceTimersByTime(800);
    });

    expect(recSpy).toHaveBeenCalledTimes(1);
    expect(recSpy).toHaveBeenCalledWith([
      { post_id: "p-10", source: "following", reason: "following", position: 20, qualified: true },
      { post_id: "p-11", source: "following", reason: "new_author", position: 21, qualified: true },
    ]);

    unmount();
    expect(activeObs.disconnect).toHaveBeenCalled();
  });

  it("4. Flush no pagehide e visibilitychange hidden usa fetch keepalive com credentials e X-CSRFToken", async () => {
    const fetchSpy = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetchSpy);
    const recSpy = vi.spyOn(apiModule, "recordFeedImpressions").mockResolvedValue({ recorded: 1 });

    const items = Array.from({ length: 52 }, (_, i) => ({
      id: `p-${i}`,
      reason: "recommended",
      position: i,
    }));
    const { getByTestId } = render(<Harness enabled={true} items={items} />);
    const obs = observers[0];

    // Qualifica 52 cards (dispara 1 lote imediato de 50 via recordFeedImpressions e sobram 2 para pagehide)
    act(() => {
      obs.trigger(
        items.map((it) => ({
          target: getByTestId(`card-${it.id}`),
          isIntersecting: true,
          intersectionRatio: 0.8,
        }))
      );
      vi.advanceTimersByTime(1000);
    });

    expect(recSpy).toHaveBeenCalledTimes(1);
    expect(recSpy.mock.calls[0][0]).toHaveLength(50);

    // Dispara pagehide para os 2 restantes
    act(() => {
      window.dispatchEvent(new Event("pagehide"));
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/feed/impressions/");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(init.keepalive).toBe(true);
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.headers["X-CSRFToken"]).toBe("csrf_abc_123");
    const parsed = JSON.parse(init.body);
    expect(parsed.items).toHaveLength(2);
    expect(parsed.items[0].position).toBe(50);
    expect(parsed.items[1].position).toBe(51);

    vi.unstubAllGlobals();
  });

  it("5. Erro 400/429 não gera reenvio em loop e aba oculta cancela timers pendentes", async () => {
    const recSpy = vi
      .spyOn(apiModule, "recordFeedImpressions")
      .mockRejectedValue({ response: { status: 429 } });
    const fetchSpy = vi.fn().mockRejectedValue(new Error("network"));
    vi.stubGlobal("fetch", fetchSpy);

    const { getByTestId } = render(<Harness enabled={true} />);
    const obs = observers[0];
    const card = getByTestId("card-p-1");

    act(() => {
      obs.trigger([{ target: card, isIntersecting: true, intersectionRatio: 0.9 }]);
      vi.advanceTimersByTime(1000);
    });
    await act(async () => {
      vi.advanceTimersByTime(800);
    });

    expect(recSpy).toHaveBeenCalledTimes(1);

    // Não reenvia em erro subsequente
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(recSpy).toHaveBeenCalledTimes(1);

    // visibilitychange hidden limpa fila sem crash mesmo se fetch rejeitar
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });

    vi.unstubAllGlobals();
  });

  it("6. Fallback seguro sem IntersectionObserver, troca de nó/opt-out e corte keepalive <= 60KB", () => {
    // Troca de nó para mesmo postId e transição enabled: true -> false limpa debounce pendente
    const recSpy = vi.spyOn(apiModule, "recordFeedImpressions").mockResolvedValue({ recorded: 1 });
    const fetchSpy = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetchSpy);

    const { getImpressionRef } = (() => {
      let apiHook;
      function Inspector({ enabled, nodeId }) {
        apiHook = useFeedImpressions({ enabled, source: "for_you" });
        return (
          <div
            data-testid={nodeId}
            ref={apiHook.getImpressionRef({ postId: "swap-1", reason: "explore", position: 0 })}
          />
        );
      }
      const res = render(<Inspector enabled={true} nodeId="node-a" />);
      const obs = observers[0];
      const nodeA = res.getByTestId("node-a");

      // visibilityState === "visible" não dispara flushKeepalive
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
      expect(fetchSpy).not.toHaveBeenCalled();

      // Qualifica e depois troca enabled para false antes de o debounce disparar
      act(() => {
        obs.trigger([{ target: nodeA, isIntersecting: true, intersectionRatio: 0.9 }]);
        vi.advanceTimersByTime(1000);
      });
      res.rerender(<Inspector enabled={false} nodeId="node-b" />);
      act(() => {
        vi.advanceTimersByTime(1000);
      });
      expect(recSpy).not.toHaveBeenCalled();
      res.unmount();
      return { getImpressionRef: apiHook.getImpressionRef };
    })();
    expect(typeof getImpressionRef).toBe("function");

    // Divide keepalive quando payload ultrapassa 60KB mesmo com < 50 itens
    const largeId = "x".repeat(2000);
    const largeItems = Array.from({ length: 40 }, (_, i) => ({
      id: `${largeId}-${i}`,
      reason: "recommended",
      position: i,
    }));
    const { getByTestId: getLarge } = render(<Harness enabled={true} items={largeItems} />);
    const obsLarge = observers[observers.length - 1];
    act(() => {
      obsLarge.trigger(
        largeItems.map((it) => ({
          target: getLarge(`card-${it.id}`),
          isIntersecting: true,
          intersectionRatio: 0.9,
        }))
      );
      vi.advanceTimersByTime(1000);
      window.dispatchEvent(new Event("pagehide"));
    });
    expect(fetchSpy.mock.calls.length).toBeGreaterThanOrEqual(2);

    vi.unstubAllGlobals();

    // Fallback sem IntersectionObserver
    delete window.IntersectionObserver;
    delete globalThis.IntersectionObserver;
    expect(() => render(<Harness enabled={true} />)).not.toThrow();
  });
});
