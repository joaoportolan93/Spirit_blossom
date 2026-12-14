import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Feed } from "../pages/Feed";
import { AuthContext } from "../hooks/useAuth";
import { api } from "../services/api";
import "../i18n";

function renderWithRouter(ui, authValue = null) {
  if (!authValue) {
    return render(<MemoryRouter>{ui}</MemoryRouter>);
  }
  return render(
    <MemoryRouter>
      <AuthContext.Provider value={authValue}>{ui}</AuthContext.Provider>
    </MemoryRouter>
  );
}

describe("Timeline Component (3 testes)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("1. Renderiza lista de publicações carregadas da API", async () => {
    const mockPosts = [
      {
        id: "post-1",
        content_text: "Primeiro post no feed",
        created_at: new Date().toISOString(),
        author: { username: "alice" },
      },
      {
        id: "post-2",
        content_text: "Segundo post no feed",
        created_at: new Date().toISOString(),
        author: { username: "bob" },
      },
    ];

    vi.spyOn(api, "get").mockResolvedValueOnce({ data: mockPosts });

    renderWithRouter(<Feed />);

    expect(screen.getByTestId("feed-loading")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Primeiro post no feed")).toBeInTheDocument();
      expect(screen.getByText("Segundo post no feed")).toBeInTheDocument();
      expect(screen.getByText("@alice")).toBeInTheDocument();
      expect(screen.getByText("@bob")).toBeInTheDocument();
    });
  });

  it("2. Exibe mensagem de estado vazio quando não há publicações", async () => {
    vi.spyOn(api, "get").mockResolvedValueOnce({ data: [] });

    renderWithRouter(<Feed />);

    await waitFor(() => {
      expect(screen.getByTestId("feed-empty")).toBeInTheDocument();
      expect(
        screen.getByText("Nenhuma publicação ainda. Siga alguém para ver atualizações!")
      ).toBeInTheDocument();
    });
  });

  it("3. Renderiza botão de 'Carregar mais' e aciona paginação", async () => {
    // 20 posts retornados simulando página cheia
    const mock20Posts = Array.from({ length: 20 }, (_, i) => ({
      id: `post-uuid-${i}`,
      content_text: `Post número ${i}`,
      created_at: new Date().toISOString(),
      author: { username: `user_${i}` },
    }));

    vi.spyOn(api, "get")
      .mockResolvedValueOnce({ data: mock20Posts })
      .mockResolvedValueOnce({
        data: [
          {
            id: "post-uuid-21",
            content_text: "Post da página 2",
            created_at: new Date().toISOString(),
            author: { username: "charlie" },
          },
        ],
      });

    renderWithRouter(<Feed />);


    await waitFor(() => {
      expect(screen.getByTestId("load-more-btn")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("load-more-btn"));

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/api/feed/following/?cursor=post-uuid-19");
      expect(screen.getByText("Post da página 2")).toBeInTheDocument();
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("4. Alterna para a aba 'Para você', chama /api/feed/for-you/, hidrata em ordem e renderiza selo", async () => {
    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({ data: [] });
      }
      if (url.startsWith("/api/feed/for-you/")) {
        return Promise.resolve({
          data: {
            items: [
              { post_id: "foryou-2", reason: "recommended", cursor: "c2" },
              {
                post_id: "foryou-1",
                reason: "hashtag_affinity",
                explanation: "arte",
                cursor: "c1",
              },
            ],
            next_cursor: "c1",
          },
        });
      }
      if (url.startsWith("/api/posts/batch/")) {
        // Devolve em ordem inversa para provar preservação da ordem de /for-you/
        return Promise.resolve({
          data: [
            {
              id: "foryou-1",
              content_text: "Post de arte",
              created_at: now,
              author: { username: "alice" },
            },
            {
              id: "foryou-2",
              content_text: "Post recomendado",
              created_at: now,
              author: { username: "diana" },
            },
          ],
        });
      }
      return Promise.resolve({ data: [] });
    });

    renderWithRouter(<Feed />);

    await waitFor(() => {
      expect(screen.getByTestId("feed-empty")).toBeInTheDocument();
    });

    const forYouTab = screen.getByRole("tab", { name: "Para você" });
    fireEvent.click(forYouTab);

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith(
        "/api/feed/for-you/?limit=20",
        expect.objectContaining({ signal: expect.any(AbortSignal) })
      );
      expect(api.get).not.toHaveBeenCalledWith("/api/feed/explore/");
      expect(screen.getByText("Post recomendado")).toBeInTheDocument();
      expect(screen.getByText("@diana")).toBeInTheDocument();
      expect(screen.getByText("Recomendado para você")).toBeInTheDocument();
      expect(screen.getByText("Porque você curte #arte")).toBeInTheDocument();
    });

    const cards = screen.getAllByTestId("post-card");
    expect(cards[0]).toHaveTextContent("Post recomendado");
    expect(cards[1]).toHaveTextContent("Post de arte");
  });

  it("5. Abre modal do compositor ao clicar no botão '+ Novo Post'", async () => {
    vi.spyOn(api, "get").mockResolvedValueOnce({ data: [] });

    renderWithRouter(<Feed />);

    const newPostBtn = screen.getByTestId("feed-new-post-btn");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(newPostBtn);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("6. Cria post pelo modal do Feed e insere no topo da timeline", async () => {
    vi.spyOn(api, "get").mockResolvedValueOnce({ data: [] });
    vi.spyOn(api, "post").mockResolvedValueOnce({
      data: {
        id: "post-created-1",
        content_text: "Post novinho criado via modal!",
        created_at: new Date().toISOString(),
        author: { username: "me" },
      },
    });

    renderWithRouter(<Feed />);

    await waitFor(() => {
      expect(screen.getByTestId("feed-empty")).toBeInTheDocument();
    });

    // Abre modal
    fireEvent.click(screen.getByTestId("feed-new-post-btn"));
    const textarea = screen.getByTestId("composer-textarea");
    fireEvent.change(textarea, { target: { value: "Post novinho criado via modal!" } });

    // Publica
    fireEvent.click(screen.getByTestId("publish-button"));

    await waitFor(() => {
      expect(screen.getByText("Post novinho criado via modal!")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("7. Exibe estado vazio na aba 'Para você' quando não há recomendações", async () => {
    vi.spyOn(api, "get")
      .mockResolvedValueOnce({ data: [] }) // following
      .mockResolvedValueOnce({ data: [] }); // for_you

    renderWithRouter(<Feed />);

    await waitFor(() => {
      expect(screen.getByTestId("feed-empty")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Para você" }));

    await waitFor(() => {
      expect(
        screen.getByText("Nenhuma recomendação para você no momento.")
      ).toBeInTheDocument();
    });
  });

  it("8. Feedback positivo remove item, Desfazer reinsere na mesma posição e exibe FD4 quando author_in_network", async () => {
    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({
          data: [
            { id: "p-1", content_text: "Post Um", created_at: now, author: { username: "ana" } },
            { id: "p-2", content_text: "Post Dois", created_at: now, author: { username: "bob" } },
            { id: "p-3", content_text: "Post Três", created_at: now, author: { username: "carol" } },
          ],
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });
    const postSpy = vi
      .spyOn(api, "post")
      .mockResolvedValueOnce({ data: { id: "fb-99", author_in_network: true } });
    const deleteSpy = vi.spyOn(api, "delete").mockResolvedValueOnce({ status: 204 });

    renderWithRouter(<Feed />, {
      user: { username: "me", algorithmic_feed_enabled: true },
    });

    await waitFor(() => {
      expect(screen.getAllByTestId("post-card")).toHaveLength(3);
    });

    // Abre menu do segundo card (index 1: Post Dois / @bob) e clica less_similar
    const menuBtns = screen.getAllByTestId("post-menu-btn");
    fireEvent.click(menuBtns[1]);
    fireEvent.click(screen.getByTestId("post-less-similar-btn"));

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith("/api/feed/feedback/", {
        feedback_type: "less_similar",
        post_id: "p-2",
        value: "",
      });
      expect(screen.queryByText("Post Dois")).not.toBeInTheDocument();
      expect(screen.getByTestId("feed-toast")).toHaveTextContent("Ajuste salvo");
      expect(screen.getByTestId("feed-toast-less-author")).toHaveTextContent(
        "Ver menos de @bob"
      );
    });

    // Desfazer reinsere exatamente na posição 1 (entre Post Um e Post Três)
    fireEvent.click(screen.getByTestId("feed-toast-undo"));

    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("/api/feed/feedback/fb-99/");
      const cards = screen.getAllByTestId("post-card");
      expect(cards).toHaveLength(3);
      expect(cards[0]).toHaveTextContent("Post Um");
      expect(cards[1]).toHaveTextContent("Post Dois");
      expect(cards[2]).toHaveTextContent("Post Três");
    });

    // Testa FD4 clicando em Ver menos de @bob direto no toast após novo feedback
    const menuBtnsAgain = screen.getAllByTestId("post-menu-btn");
    fireEvent.click(menuBtnsAgain[1]);
    // Re-mock post response com author_in_network: true para acionar botão FD4
    postSpy
      .mockResolvedValueOnce({ data: { id: "fb-101", author_in_network: true } })
      .mockResolvedValueOnce({ data: { id: "fb-102", author_in_network: false } });
    fireEvent.click(screen.getByTestId("post-less-similar-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("feed-toast-less-author")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId("feed-toast-less-author"));

    await waitFor(() => {
      expect(postSpy).toHaveBeenLastCalledWith("/api/feed/feedback/", {
        feedback_type: "less_author",
        post_id: "p-2",
        value: "",
      });
    });
  });

  it("9. Erro no POST não remove item e erro no DELETE mantém item removido", async () => {
    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({
          data: [{ id: "p-1", content_text: "Post Seguro", created_at: now, author: { username: "ana" } }],
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });
    vi.spyOn(api, "post")
      .mockRejectedValueOnce(new Error("server error"))
      .mockResolvedValueOnce({ data: { id: "fb-err", author_in_network: false } });
    vi.spyOn(api, "delete").mockRejectedValueOnce(new Error("delete fail"));

    renderWithRouter(<Feed />, {
      user: { username: "me", algorithmic_feed_enabled: true },
    });

    await waitFor(() => expect(screen.getByText("Post Seguro")).toBeInTheDocument());

    // Falha no POST -> item permanece visível e mostra erro
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-hide-btn"));

    await waitFor(() => {
      expect(screen.getByText("Post Seguro")).toBeInTheDocument();
      expect(screen.getByTestId("feed-toast")).toBeInTheDocument();
    });

    // POST funciona, depois DELETE falha -> item continua removido e mostra erro
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-hide-btn"));

    await waitFor(() => expect(screen.queryByText("Post Seguro")).not.toBeInTheDocument());
    fireEvent.click(screen.getByTestId("feed-toast-undo"));

    await waitFor(() => {
      expect(screen.queryByText("Post Seguro")).not.toBeInTheDocument();
      expect(screen.getByTestId("feed-toast")).toHaveTextContent("Não foi possível desfazer");
    });
  });

  it("10. Oculta a aba 'Para você' quando algorithmic_feed_enabled=false, volta para Seguindo e NÃO envia impressões", async () => {
    vi.useFakeTimers();
    let observerCallback = null;
    const MockIO = vi.fn((cb) => {
      observerCallback = cb;
      return {
        observe: vi.fn(),
        unobserve: vi.fn(),
        disconnect: vi.fn(),
      };
    });
    vi.stubGlobal("IntersectionObserver", MockIO);

    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({
          data: [{ id: "f-1", content_text: "Post Seguindo", created_at: now, author: { username: "ana" } }],
        });
      }
      if (url.startsWith("/api/feed/for-you/")) {
        return Promise.resolve({
          data: {
            items: [{ post_id: "fy-1", reason: "recommended", cursor: "c1" }],
            next_cursor: null,
          },
        });
      }
      if (url.startsWith("/api/posts/batch/")) {
        return Promise.resolve({
          data: [{ id: "fy-1", content_text: "Post Para você", created_at: now, author: { username: "bia" } }],
        });
      }
      return Promise.resolve({ data: [] });
    });
    const postSpy = vi.spyOn(api, "post").mockResolvedValue({ data: { recorded: 1 } });

    const { rerender } = render(
      <MemoryRouter>
        <AuthContext.Provider value={{ user: { username: "me", algorithmic_feed_enabled: false } }}>
          <Feed />
        </AuthContext.Provider>
      </MemoryRouter>
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText("Post Seguindo")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Seguindo" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Para você" })).not.toBeInTheDocument();
    expect(MockIO).not.toHaveBeenCalled();
    expect(observerCallback).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(postSpy).not.toHaveBeenCalled();

    // Quando reativa -> aba Para você aparece; se desativar enquanto está nela -> volta para Seguindo
    rerender(
      <MemoryRouter>
        <AuthContext.Provider value={{ user: { username: "me", algorithmic_feed_enabled: true } }}>
          <Feed />
        </AuthContext.Provider>
      </MemoryRouter>
    );
    const forYouTab = screen.getByRole("tab", { name: "Para você" });
    fireEvent.click(forYouTab);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText("Post Para você")).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <AuthContext.Provider value={{ user: { username: "me", algorithmic_feed_enabled: false } }}>
          <Feed />
        </AuthContext.Provider>
      </MemoryRouter>
    );
    expect(screen.queryByRole("tab", { name: "Para você" })).not.toBeInTheDocument();
    expect(screen.getByText("Post Seguindo")).toBeInTheDocument();
  });

  it("11. Envia impressões com position global entre páginas quando algorithmic_feed_enabled=true", async () => {
    vi.useFakeTimers();
    let observerCallback = null;
    const observedNodes = [];
    const MockIO = vi.fn((cb) => {
      observerCallback = cb;
      return {
        observe: (node) => observedNodes.push(node),
        unobserve: vi.fn(),
        disconnect: vi.fn(),
      };
    });
    vi.stubGlobal("IntersectionObserver", MockIO);

    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({ data: [] });
      }
      if (url === "/api/feed/for-you/?limit=20") {
        return Promise.resolve({
          data: {
            items: [{ post_id: "fy-p1", reason: "explore", cursor: "c1" }],
            next_cursor: "c1",
          },
        });
      }
      if (url === "/api/feed/for-you/?cursor=c1&limit=20") {
        return Promise.resolve({
          data: {
            items: [{ post_id: "fy-p2", reason: "new_author", cursor: "c2" }],
            next_cursor: null,
          },
        });
      }
      if (url.includes("fy-p1")) {
        return Promise.resolve({
          data: [{ id: "fy-p1", content_text: "Página 1", created_at: now, author: { username: "a1" } }],
        });
      }
      if (url.includes("fy-p2")) {
        return Promise.resolve({
          data: [{ id: "fy-p2", content_text: "Página 2", created_at: now, author: { username: "a2" } }],
        });
      }
      return Promise.resolve({ data: [] });
    });
    const postSpy = vi.spyOn(api, "post").mockResolvedValue({ data: { recorded: 1 } });

    renderWithRouter(<Feed />, {
      user: { username: "me", algorithmic_feed_enabled: true },
    });

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Para você" }));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByText("Página 1")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("load-more-btn"));

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText("Página 2")).toBeInTheDocument();

    const cards = screen.getAllByTestId("post-card");
    expect(cards).toHaveLength(2);

    await act(async () => {
      observerCallback([
        { target: cards[0], isIntersecting: true, intersectionRatio: 0.7 },
        { target: cards[1], isIntersecting: true, intersectionRatio: 0.7 },
      ]);
      vi.advanceTimersByTime(1900);
    });

    expect(postSpy).toHaveBeenCalledWith("/api/feed/impressions/", {
      items: [
        { post_id: "fy-p1", source: "for_you", reason: "explore", position: 0, qualified: true },
        { post_id: "fy-p2", source: "for_you", reason: "new_author", position: 1, qualified: true },
      ],
    });
  });

  it("12. Cancela requisição de Para você ao trocar de aba (proteção contra race)", async () => {
    let capturedSignal = null;
    vi.spyOn(api, "get").mockImplementation((url, config) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({ data: [] });
      }
      if (url.startsWith("/api/feed/for-you/")) {
        capturedSignal = config?.signal;
        return new Promise(() => {});
      }
      return Promise.resolve({ data: [] });
    });

    renderWithRouter(<Feed />);

    await waitFor(() => expect(screen.getByTestId("feed-empty")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("tab", { name: "Para você" }));
    expect(capturedSignal).toBeDefined();
    expect(capturedSignal.aborted).toBe(false);

    fireEvent.click(screen.getByRole("tab", { name: "Seguindo" }));
    expect(capturedSignal.aborted).toBe(true);
  });

  it("13. Feedback, Desfazer, erro no botão FD4 e fechamento do toast funcionam na aba Para você", async () => {
    const now = new Date().toISOString();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({ data: [] });
      }
      if (url.startsWith("/api/feed/for-you/")) {
        return Promise.resolve({
          data: [
            { post_id: "fy-1", reason: "recommended", cursor: "c1" },
            { post_id: "fy-2", reason: "explore", cursor: "c2" },
          ],
        });
      }
      if (url.startsWith("/api/posts/batch/")) {
        return Promise.resolve({
          data: [
            { id: "fy-1", content_text: "Algo Um", created_at: now, author: { username: "bia" } },
            { id: "fy-2", content_text: "Algo Dois", created_at: now, author: { username: "leo" } },
          ],
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });

    const postSpy = vi
      .spyOn(api, "post")
      .mockResolvedValueOnce({ data: { id: "fb-fy-1", author_in_network: true } })
      .mockRejectedValueOnce(new Error("fd4 err"));
    const deleteSpy = vi.spyOn(api, "delete").mockResolvedValueOnce({ status: 204 });

    renderWithRouter(<Feed />);

    await waitFor(() => expect(screen.getByTestId("feed-empty")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Para você" }));

    await waitFor(() => expect(screen.getAllByTestId("post-card")).toHaveLength(2));

    // Hide no card 0 da aba Para você -> remove e exibe toast + botão FD4
    fireEvent.click(screen.getAllByTestId("post-menu-btn")[0]);
    fireEvent.click(screen.getByTestId("post-hide-btn"));

    await waitFor(() => {
      expect(screen.queryByText("Algo Um")).not.toBeInTheDocument();
      expect(screen.getByTestId("feed-toast-less-author")).toBeInTheDocument();
    });

    // Erro ao clicar no botão FD4 do toast exibe aviso de erro e permite fechar manualmente
    fireEvent.click(screen.getByTestId("feed-toast-less-author"));
    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId("feed-toast")).toHaveTextContent(
        "Não foi possível salvar seu ajuste"
      );
    });
    fireEvent.click(screen.getByTestId("feed-toast-close"));
    expect(screen.queryByTestId("feed-toast")).not.toBeInTheDocument();

    // Novo feedback bem-sucedido na aba Para você e Desfazer reinsere no índice 0
    postSpy.mockResolvedValueOnce({ data: { id: "fb-fy-2", author_in_network: false } });
    fireEvent.click(screen.getAllByTestId("post-menu-btn")[0]);
    fireEvent.click(screen.getByTestId("post-less-similar-btn"));

    await waitFor(() => expect(screen.queryByText("Algo Dois")).not.toBeInTheDocument());
    fireEvent.click(screen.getByTestId("feed-toast-undo"));

    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("/api/feed/feedback/fb-fy-2/");
      expect(screen.getByText("Algo Dois")).toBeInTheDocument();
    });
  });

  it("14. Trata erro ao carregar Para você sem quebrar e auto-oculta toast após timeout", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/feed/following/")) {
        return Promise.resolve({
          data: [{ id: "p-t", content_text: "Post Timer", created_at: new Date().toISOString(), author: { username: "ana" } }],
        });
      }
      if (url.startsWith("/api/feed/for-you/")) {
        return Promise.reject(new Error("network fail"));
      }
      return Promise.resolve({ data: [] });
    });
    vi.spyOn(api, "post").mockResolvedValueOnce({
      data: { id: "fb-timer", author_in_network: false },
    });

    renderWithRouter(<Feed />);

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    // Toast fecha automaticamente após 8s
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-hide-btn"));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId("feed-toast")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(8100);
    });
    expect(screen.queryByTestId("feed-toast")).not.toBeInTheDocument();

    // Erro na aba Para você cai para estado vazio seguro sem lançar erro
    fireEvent.click(screen.getByRole("tab", { name: "Para você" }));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId("feed-empty")).toBeInTheDocument();
  });
});
