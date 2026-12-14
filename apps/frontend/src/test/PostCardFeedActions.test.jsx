import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { PostCard } from "../components/PostCard";
import * as apiModule from "../services/api";
import "../i18n";

const basePost = {
  id: "post-abc",
  content_text: "Post sobre culinária #bolo #chocolate",
  created_at: new Date().toISOString(),
  author: { username: "alice" },
  visibility: "public",
  likes_count: 1,
  bookmarks_count: 0,
  comments_count: 0,
};

function renderPost(post, props = {}) {
  return render(
    <MemoryRouter>
      <PostCard post={post} {...props} />
    </MemoryRouter>
  );
}

describe("PostCard — selo de motivo e ações de feedback (C1)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("1. Exibe os 3 itens de feedback apenas para !isOwner e nunca exibe botões por #hashtag", async () => {
    const onFeedAction = vi.fn().mockResolvedValue({});

    // Dono do post NÃO vê os 3 itens
    const { rerender } = renderPost(basePost, {
      currentUser: { username: "alice" },
      onFeedAction,
    });
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    expect(screen.queryByTestId("post-hide-btn")).not.toBeInTheDocument();
    expect(screen.queryByTestId("post-less-similar-btn")).not.toBeInTheDocument();
    expect(screen.queryByTestId("post-less-author-btn")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("post-menu-btn"));

    // Terceiro vê exatamente os 3 itens e nenhum botão por hashtag
    rerender(
      <MemoryRouter>
        <PostCard
          post={basePost}
          currentUser={{ username: "bob" }}
          onFeedAction={onFeedAction}
        />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    expect(screen.getByTestId("post-hide-btn")).toHaveTextContent("Ocultar esta publicação");
    expect(screen.getByTestId("post-less-similar-btn")).toHaveTextContent(
      "Ver menos posts como esse"
    );
    expect(screen.getByTestId("post-less-author-btn")).toHaveTextContent("Ver menos de @alice");
    expect(screen.queryByText(/#bolo/i)).toBeInTheDocument(); // apenas no texto do post
    expect(screen.getByTestId("post-menu-dropdown").textContent).not.toMatch(/#bolo|#chocolate/);
  });

  it("2. Cada ação dispara onFeedAction correto, fecha o menu e bloqueia duplo clique", async () => {
    let resolveAction;
    const onFeedAction = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveAction = resolve;
          })
      )
      .mockResolvedValue({});

    renderPost(basePost, { currentUser: { username: "bob" }, onFeedAction });

    // hide_post com proteção contra duplo clique enquanto pendente
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-hide-btn"));
    expect(onFeedAction).toHaveBeenCalledTimes(1);
    expect(onFeedAction).toHaveBeenLastCalledWith({
      feedbackType: "hide_post",
      post: basePost,
    });
    expect(screen.queryByTestId("post-menu-dropdown")).not.toBeInTheDocument();

    // Enquanto pendente, reabrir menu não permite disparar de novo
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    expect(screen.getByTestId("post-hide-btn")).toBeDisabled();
    fireEvent.click(screen.getByTestId("post-less-similar-btn"));
    expect(onFeedAction).toHaveBeenCalledTimes(1);

    resolveAction({});
    await waitFor(() => {
      expect(screen.getByTestId("post-less-similar-btn")).not.toBeDisabled();
    });

    // less_similar
    fireEvent.click(screen.getByTestId("post-less-similar-btn"));
    await waitFor(() => {
      expect(onFeedAction).toHaveBeenLastCalledWith({
        feedbackType: "less_similar",
        post: basePost,
      });
    });

    // less_author
    await waitFor(() => expect(screen.queryByTestId("post-menu-dropdown")).not.toBeInTheDocument());
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    await waitFor(() => expect(screen.getByTestId("post-less-author-btn")).not.toBeDisabled());
    fireEvent.click(screen.getByTestId("post-less-author-btn"));
    await waitFor(() => {
      expect(onFeedAction).toHaveBeenLastCalledWith({
        feedbackType: "less_author",
        post: basePost,
      });
    });
  });

  it("3. Exibe erro quando ação falha e usa fallback createFeedFeedback se onFeedAction não for passado", async () => {
    const createSpy = vi
      .spyOn(apiModule, "createFeedFeedback")
      .mockRejectedValueOnce(new Error("fail"));

    renderPost(basePost, { currentUser: { username: "bob" } });
    fireEvent.click(screen.getByTestId("post-menu-btn"));
    fireEvent.click(screen.getByTestId("post-hide-btn"));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        feedback_type: "hide_post",
        post_id: "post-abc",
      });
      expect(screen.getByTestId("post-feed-action-error")).toBeInTheDocument();
    });
  });

  it("4. Renderiza selo discreto apenas com showFeedReason=true e motivo válido", () => {
    const { rerender } = renderPost(basePost, {
      showFeedReason: false,
      feedReason: "hashtag_affinity",
      feedExplanation: "arte",
    });
    expect(screen.queryByTestId("post-feed-reason")).not.toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <PostCard
          post={basePost}
          showFeedReason={true}
          feedReason="hashtag_affinity"
          feedExplanation="arte"
        />
      </MemoryRouter>
    );
    expect(screen.getByTestId("post-feed-reason")).toHaveTextContent("#arte");

    // Motivo desconhecido ou explanation ausente -> sem selo, sem quebrar
    rerender(
      <MemoryRouter>
        <PostCard post={basePost} showFeedReason={true} feedReason="desconhecido" />
      </MemoryRouter>
    );
    expect(screen.queryByTestId("post-feed-reason")).not.toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <PostCard post={basePost} showFeedReason={true} feedReason="hashtag_affinity" />
      </MemoryRouter>
    );
    expect(screen.queryByTestId("post-feed-reason")).not.toBeInTheDocument();
  });
});
