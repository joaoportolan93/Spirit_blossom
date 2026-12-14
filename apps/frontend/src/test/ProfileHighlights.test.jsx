import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { Profile } from "../pages/Profile";
import { AuthContext } from "../hooks/useAuth";
import * as apiModule from "../services/api";
import "../i18n";

const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

function renderProfile({ viewer = { username: "ana" }, target = "ana" } = {}) {
  return render(
    <AuthContext.Provider value={{ user: viewer, loading: false, login: vi.fn(), logout: vi.fn() }}>
      <MemoryRouter initialEntries={[`/profile/${target}`]}>
        <Routes>
          <Route path="/profile/:username" element={<Profile />} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>
  );
}

const makeHighlightPost = (idx, contentOverride = null) => ({
  id: `hl-p-${idx}`,
  kind: "post",
  position: idx,
  caption: "",
  image_url: null,
  post: {
    id: `post-${idx}`,
    content_text: contentOverride ?? `Post viral #${idx}`,
    created_at: new Date().toISOString(),
    author: { username: "ana", display_name: "Ana Clara" },
    likes_count: 100 + idx,
    comments_count: 10,
    bookmarks_count: 5,
  },
});

describe("Destaques / Fixados do Perfil (carrossel 5 itens + arrastar + modal unificado)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockNavigate.mockReset();
  });

  it("1. Renderiza cards de post (com nome/@autor/métricas) e foto limpa (sem texto duplicado), arrasta, abre lightbox e desafixa", async () => {
    const highlights = [
      makeHighlightPost(1),
      {
        id: "hl-photo-1",
        kind: "photo",
        position: 1,
        caption: "",
        image_url: "/media/profile_highlights/foto.jpg",
        post: null,
      },
      {
        id: "hl-photo-2",
        kind: "photo",
        position: 2,
        caption: "TESTE_SEM_ESPACO_QUEBRA_LINHA_SEGURA",
        image_url: "/media/profile_highlights/foto2.jpg",
        post: null,
      },
      makeHighlightPost(
        3,
        "Este é um post propositalmente muito longo para testar o corte automático em cento e quarenta caracteres garantindo que o card não estique demais na vertical e mostre Ler mais."
      ),
      makeHighlightPost(4),
    ];

    vi.spyOn(apiModule.api, "get").mockResolvedValueOnce({
      data: {
        id: "u-ana",
        username: "ana",
        display_name: "Ana Clara",
        bio: "",
        posts_count: 4,
        followers_count: 10,
        following_count: 5,
        is_private: false,
        is_following: false,
        posts: [highlights[0].post],
        highlights,
      },
    });
    const delSpy = vi.spyOn(apiModule.api, "delete").mockResolvedValueOnce({ status: 204 });

    renderProfile({ viewer: { username: "ana" }, target: "ana" });

    const carousel = await screen.findByTestId("highlights-carousel");
    expect(screen.getByText(/Fixados \(5\/5\)/i)).toBeInTheDocument();

    // Card de post exibe nome, @username, texto e contadores
    const postCard = screen.getByTestId("highlight-card-hl-p-1");
    expect(within(postCard).getByText("Ana Clara")).toBeInTheDocument();
    expect(within(postCard).getByText("@ana")).toBeInTheDocument();
    expect(within(postCard).getByText("Post viral #1")).toBeInTheDocument();
    expect(within(postCard).getByText("101")).toBeInTheDocument();

    // Card de foto mantém formato retrato compacto (140x168) igual no mobile e desktop
    const photoCardNoCaption = screen.getByTestId("highlight-card-hl-photo-1");
    expect(within(photoCardNoCaption).queryByText(/Clique para ampliar/i)).not.toBeInTheDocument();
    expect(within(photoCardNoCaption).queryByText(/Foto fixada/i)).not.toBeInTheDocument();
    expect(photoCardNoCaption.className).toMatch(/(^|\s)w-\[140px\](\s|$)/);
    expect(photoCardNoCaption.className).toMatch(/(^|\s)h-\[168px\](\s|$)/);
    expect(postCard.className).toMatch(/(^|\s)h-\[168px\](\s|$)/);

    // Post longo é limitado a 140 caracteres + "..." e exibe "Ler mais"
    const longPostCard = screen.getByTestId("highlight-card-hl-p-3");
    expect(within(longPostCard).getByText(/Ler mais/i)).toBeInTheDocument();
    expect(within(longPostCard).queryByText(/estique demais na vertical/)).not.toBeInTheDocument();

    // Setas e Drag-to-scroll alteram scrollLeft sem navegar
    carousel.scrollLeft = 0;
    fireEvent.click(screen.getByTestId("highlights-next-btn"));
    expect(carousel.scrollLeft).toBeGreaterThan(0);

    carousel.scrollLeft = 0;
    fireEvent.mouseDown(carousel, { clientX: 300 });
    fireEvent.mouseMove(carousel, { clientX: 140 });
    fireEvent.mouseUp(carousel);
    expect(carousel.scrollLeft).toBeGreaterThan(0);

    fireEvent.click(postCard);
    expect(mockNavigate).not.toHaveBeenCalled();

    // No próximo tick, clique real na foto com legenda abre lightbox com quebra de linha segura
    await new Promise((r) => setTimeout(r, 10));
    fireEvent.click(screen.getByTestId("highlight-card-hl-photo-2"));
    const lightbox = screen.getByTestId("highlight-photo-lightbox");
    expect(lightbox).toBeInTheDocument();
    expect(within(lightbox).getByText("TESTE_SEM_ESPACO_QUEBRA_LINHA_SEGURA")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("highlight-lightbox-close"));
    expect(screen.queryByTestId("highlight-photo-lightbox")).not.toBeInTheDocument();

    fireEvent.click(postCard);
    expect(mockNavigate).toHaveBeenCalledWith("/post/post-1");

    // Desafixar item remove do carrossel e atualiza contador para 4/5
    fireEvent.click(screen.getByTestId("unpin-highlight-hl-photo-1"));
    await waitFor(() => {
      expect(delSpy).toHaveBeenCalledWith("/api/social/highlights/hl-photo-1/");
      expect(screen.queryByTestId("highlight-card-hl-photo-1")).not.toBeInTheDocument();
      expect(screen.getByText(/Fixados \(4\/5\)/i)).toBeInTheDocument();
    });
  });

  it("2. Fixa e desafixa direto pelo menu '...' do PostCard e avisa ao atingir limite 5/5", async () => {
    const postToPin = {
      id: "post-new",
      content_text: "Novo post para fixar",
      created_at: new Date().toISOString(),
      author: { username: "ana", display_name: "Ana" },
      likes_count: 10,
      comments_count: 1,
      bookmarks_count: 0,
    };

    vi.spyOn(apiModule.api, "get").mockResolvedValueOnce({
      data: {
        id: "u-ana",
        username: "ana",
        posts_count: 1,
        followers_count: 0,
        following_count: 0,
        is_private: false,
        posts: [postToPin],
        highlights: [],
      },
    });
    const postSpy = vi
      .spyOn(apiModule.api, "post")
      .mockResolvedValueOnce({
        data: {
          id: "hl-new",
          kind: "post",
          position: 0,
          caption: "",
          image_url: null,
          post: postToPin,
        },
      })
      .mockRejectedValueOnce({
        response: { data: { detail: "Limite de 5 fixados atingido — desafixe um." } },
      });

    renderProfile({ viewer: { username: "ana" }, target: "ana" });
    await screen.findByText("Novo post para fixar");

    fireEvent.click(screen.getByTestId("post-menu-btn"));
    expect(screen.getByTestId("post-pin-highlight-btn")).toHaveTextContent("Fixar nos destaques");
    fireEvent.click(screen.getByTestId("post-pin-highlight-btn"));

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith("/api/social/highlights/", {
        kind: "post",
        post_id: "post-new",
      });
      expect(screen.getByTestId("highlight-card-hl-new")).toBeInTheDocument();
      expect(screen.getByText(/Fixados \(1\/5\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("post-menu-btn"));
    const delSpy = vi.spyOn(apiModule.api, "delete").mockResolvedValueOnce({ status: 204 });
    fireEvent.click(screen.getByTestId("post-pin-highlight-btn"));

    await waitFor(() => {
      expect(delSpy).toHaveBeenCalledWith("/api/social/highlights/hl-new/");
      expect(screen.queryByTestId("highlight-card-hl-new")).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-pin-highlight-btn"));
    await waitFor(() => {
      expect(
        screen.getByText("Limite de 5 fixados atingido — desafixe um.")
      ).toBeInTheDocument();
    });
  });

  it("3. Modal unificado '+ Fixar' permite pesquisar e fixar post OU enviar foto com botão 'Cancelar' correto; visitante não vê ações", async () => {
    const p1 = {
      id: "p-caf",
      content_text: "Receita especial de café coado",
      created_at: new Date().toISOString(),
      author: { username: "ana", display_name: "Ana" },
      likes_count: 15,
      comments_count: 2,
      bookmarks_count: 3,
    };
    const p2 = {
      id: "p-codigo",
      content_text: "Dicas de React e Vite",
      created_at: new Date().toISOString(),
      author: { username: "ana", display_name: "Ana" },
      likes_count: 8,
      comments_count: 0,
      bookmarks_count: 1,
    };

    vi.spyOn(apiModule.api, "get").mockImplementation((url) => {
      if (url.startsWith("/api/posts/search/")) {
        return Promise.resolve({ data: [p1] });
      }
      return Promise.resolve({
        data: {
          id: "u-ana",
          username: "ana",
          posts_count: 2,
          followers_count: 0,
          following_count: 0,
          is_private: false,
          posts: [p1, p2],
          highlights: [],
        },
      });
    });

    const postSpy = vi
      .spyOn(apiModule.api, "post")
      .mockResolvedValueOnce({
        data: { id: "hl-caf", kind: "post", position: 0, caption: "", image_url: null, post: p1 },
      })
      .mockResolvedValueOnce({
        data: {
          id: "hl-img-2",
          kind: "photo",
          position: 1,
          caption: "Paisagem SP",
          image_url: "/media/profile_highlights/sp.jpg",
          post: null,
        },
      });

    const { unmount } = renderProfile({ viewer: { username: "ana" }, target: "ana" });
    await screen.findByTestId("add-highlight-btn");

    // Abre modal unificado -> aba Publicação com pesquisa
    fireEvent.click(screen.getByTestId("add-highlight-btn"));
    const modal = screen.getByTestId("highlight-modal");
    expect(within(modal).getByTestId("highlight-post-search-input")).toBeInTheDocument();

    // Pesquisa por "café" e fixa p1
    fireEvent.change(within(modal).getByTestId("highlight-post-search-input"), {
      target: { value: "café" },
    });
    await waitFor(() => {
      expect(within(modal).getByText("Receita especial de café coado")).toBeInTheDocument();
      expect(within(modal).queryByText("Dicas de React e Vite")).not.toBeInTheDocument();
    });

    fireEvent.click(within(modal).getByTestId("pin-post-option-p-caf"));
    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith("/api/social/highlights/", {
        kind: "post",
        post_id: "p-caf",
      });
      expect(screen.getByTestId("highlight-card-hl-caf")).toBeInTheDocument();
    });

    // Reabre modal -> muda para aba Foto -> valida texto "Cancelar" (nunca common.cancel) e envia foto
    fireEvent.click(screen.getByTestId("add-highlight-btn"));
    fireEvent.click(screen.getByTestId("highlight-tab-photo"));
    expect(screen.getByText("Cancelar")).toBeInTheDocument();

    const file = new File(["png"], "sp.png", { type: "image/png" });
    fireEvent.change(screen.getByTestId("highlight-photo-input"), { target: { files: [file] } });
    fireEvent.change(screen.getByTestId("highlight-caption-input"), {
      target: { value: "Paisagem SP" },
    });
    fireEvent.click(screen.getByTestId("submit-highlight-photo-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("highlight-card-hl-img-2")).toHaveTextContent("Paisagem SP");
    });

    unmount();

    // Visitante não vê + Fixar nem Desafixar
    renderProfile({ viewer: { username: "visitante" }, target: "ana" });
    await waitFor(() => expect(screen.getByText("Receita especial de café coado")).toBeInTheDocument());
    expect(screen.queryByTestId("add-highlight-btn")).not.toBeInTheDocument();
  });
});
