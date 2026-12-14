import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { Settings } from "../pages/Settings";
import { SettingsFeed } from "../pages/settings/SettingsFeed";
import { AuthContext } from "../hooks/useAuth";
import * as apiModule from "../services/api";
import "../i18n";

function renderSettingsFeed({
  user = { username: "alice", algorithmic_feed_enabled: true },
  setUser = vi.fn(),
  route = "/settings/feed",
} = {}) {
  const authValue = {
    user,
    setUser,
    loading: false,
    login: vi.fn(),
    logout: vi.fn(),
  };

  return render(
    <AuthContext.Provider value={authValue}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path="/settings" element={<Settings />}>
            <Route path="feed" element={<SettingsFeed />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>
  );
}

describe("SettingsFeed (C3 simplificado)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("1. Renderiza item Feed, NÃO exibe card técnico nem botão manual de histórico, e desativar limpa histórico automaticamente", async () => {
    const setUser = vi.fn();
    vi.spyOn(apiModule, "getUserSettings").mockResolvedValue({
      algorithmic_feed_enabled: true,
    });
    vi.spyOn(apiModule, "getFeedFeedbacks").mockResolvedValue({
      items: [
        {
          id: "fb-1",
          feedback_type: "less_author",
          post_id: "p-1",
          post_removed: false,
          author_username: "bob",
          post_excerpt: "",
          value: "bob",
        },
      ],
    });
    const transparencySpy = vi.spyOn(apiModule, "getFeedTransparency");
    const updateSpy = vi
      .spyOn(apiModule, "updateUserSettings")
      .mockResolvedValue({ algorithmic_feed_enabled: false });
    const clearSpy = vi.spyOn(apiModule, "deleteFeedHistory").mockResolvedValueOnce(undefined);

    renderSettingsFeed({ setUser });

    expect(screen.getByRole("link", { name: /Feed/i })).toHaveAttribute("href", "/settings/feed");
    expect(screen.queryByTestId("feed-transparency-card")).not.toBeInTheDocument();
    expect(screen.queryByTestId("clear-feed-history-btn")).not.toBeInTheDocument();
    expect(transparencySpy).not.toHaveBeenCalled();

    const toggle = await screen.findByTestId("feed-algorithmic-toggle");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByTestId("feed-disabled-notice")).not.toBeInTheDocument();

    // Ícone "i" exibe explicação ao passar o mouse / focar
    const infoBtn = screen.getByTestId("feed-info-trigger");
    expect(screen.queryByTestId("feed-info-tooltip")).not.toBeInTheDocument();
    fireEvent.mouseEnter(infoBtn);
    const tooltip = screen.getByTestId("feed-info-tooltip");
    expect(tooltip).toHaveTextContent("Para você");
    expect(tooltip).toHaveTextContent("reativar");
    fireEvent.mouseLeave(infoBtn);
    expect(screen.queryByTestId("feed-info-tooltip")).not.toBeInTheDocument();

    // Desativar -> salva preferência, limpa histórico automaticamente e limpa ajustes
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ algorithmic_feed_enabled: false });
      expect(clearSpy).toHaveBeenCalledTimes(1);
      expect(setUser).toHaveBeenCalledTimes(1);
      expect(toggle).toHaveAttribute("aria-checked", "false");
      expect(screen.getByTestId("feed-toggle-status")).toHaveTextContent(
        "histórico anterior apagado"
      );
      expect(screen.queryByTestId("feed-disabled-notice")).not.toBeInTheDocument();
      expect(screen.getByTestId("feed-feedbacks-empty")).toBeInTheDocument();
    });
  });

  it("2. Reativar não apaga histórico e erro no PATCH faz rollback sem chamar deleteFeedHistory", async () => {
    const setUser = vi.fn();
    vi.spyOn(apiModule, "getUserSettings").mockResolvedValue({
      algorithmic_feed_enabled: false,
    });
    vi.spyOn(apiModule, "getFeedFeedbacks").mockResolvedValue({ items: [] });
    const clearSpy = vi.spyOn(apiModule, "deleteFeedHistory").mockResolvedValue(undefined);
    const updateSpy = vi
      .spyOn(apiModule, "updateUserSettings")
      .mockResolvedValueOnce({ algorithmic_feed_enabled: true })
      .mockRejectedValueOnce(new Error("fail"));

    renderSettingsFeed({
      user: { username: "alice", algorithmic_feed_enabled: false },
      setUser,
    });

    const toggle = await screen.findByTestId("feed-algorithmic-toggle");
    expect(toggle).toHaveAttribute("aria-checked", "false");
    // Clique no ícone "i" alterna tooltip para dispositivos sem hover
    const infoBtn = screen.getByTestId("feed-info-trigger");
    fireEvent.click(infoBtn);
    expect(screen.getByTestId("feed-info-tooltip")).toBeInTheDocument();
    fireEvent.blur(infoBtn);
    expect(screen.queryByTestId("feed-info-tooltip")).not.toBeInTheDocument();

    // Reativa com sucesso e não apaga histórico
    fireEvent.click(toggle);
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ algorithmic_feed_enabled: true });
      expect(clearSpy).not.toHaveBeenCalled();
      expect(toggle).toHaveAttribute("aria-checked", "true");
    });

    // Erro ao tentar desativar -> rollback para true e NÃO chama deleteFeedHistory
    fireEvent.click(toggle);
    await waitFor(() => {
      expect(toggle).toHaveAttribute("aria-checked", "true");
      expect(clearSpy).not.toHaveBeenCalled();
      expect(screen.getByTestId("feed-toggle-status")).toHaveTextContent("Erro ao salvar");
    });
  });

  it("3. Lista ajustes com author_username, post_excerpt, post_removed (FD5) e permite remover", async () => {
    vi.spyOn(apiModule, "getUserSettings").mockResolvedValue({ algorithmic_feed_enabled: true });
    vi.spyOn(apiModule, "getFeedFeedbacks").mockResolvedValue({
      items: [
        {
          id: "fb-1",
          feedback_type: "less_author",
          post_id: "p-1",
          post_removed: false,
          author_username: "bob",
          post_excerpt: "",
          value: "bob",
        },
        {
          id: "fb-2",
          feedback_type: "less_similar",
          post_id: "p-2",
          post_removed: false,
          author_username: "carol",
          post_excerpt: "Receita de bolo de cenoura",
          value: "",
        },
        {
          id: "fb-3",
          feedback_type: "hide_post",
          post_id: "p-3",
          post_removed: true,
          author_username: null,
          post_excerpt: "",
          value: "",
        },
      ],
    });
    const deleteSpy = vi
      .spyOn(apiModule, "deleteFeedFeedback")
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new Error("delete err"));

    renderSettingsFeed();

    await waitFor(() => {
      expect(screen.getByText(/@bob/i)).toBeInTheDocument();
      expect(screen.getByText(/Receita de bolo de cenoura/i)).toBeInTheDocument();
      expect(screen.getByText(/Publicação removida \(sem efeito\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("remove-feedback-fb-3"));
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("fb-3");
      expect(screen.queryByTestId("remove-feedback-fb-3")).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("remove-feedback-fb-1"));
    await waitFor(() => {
      expect(screen.getByTestId("remove-feedback-fb-1")).toBeInTheDocument();
      expect(screen.getByTestId("feed-feedbacks-error")).toBeInTheDocument();
    });
  });

  it("4. Se deleteFeedHistory falhar ao desativar, mantém opt-out salvo e exibe aviso parcial", async () => {
    vi.spyOn(apiModule, "getUserSettings").mockResolvedValue({ algorithmic_feed_enabled: true });
    vi.spyOn(apiModule, "getFeedFeedbacks").mockRejectedValue(new Error("err fb"));
    vi.spyOn(apiModule, "updateUserSettings").mockResolvedValueOnce({
      algorithmic_feed_enabled: false,
    });
    vi.spyOn(apiModule, "deleteFeedHistory").mockRejectedValueOnce(new Error("err clear"));

    renderSettingsFeed();

    await waitFor(() => {
      expect(screen.getByTestId("feed-feedbacks-error")).toBeInTheDocument();
    });

    const toggle = screen.getByTestId("feed-algorithmic-toggle");
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(toggle).toHaveAttribute("aria-checked", "false");
      expect(screen.getByTestId("feed-toggle-status")).toHaveTextContent(
        "não foi possível apagar todo o histórico"
      );
    });
  });
});
