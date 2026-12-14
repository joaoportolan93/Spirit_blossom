import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Navbar } from "../components/Navbar";
import { AuthContext } from "../hooks/useAuth";
import * as apiModule from "../services/api";
import "../i18n";

vi.mock("../components/NotificationBell", () => ({
  NotificationBell: () => <div data-testid="mock-notification-bell" />,
}));

function renderNavbar(user = null, logout = vi.fn(), initialEntries = ["/"]) {
  const authValue = {
    user,
    loading: false,
    login: vi.fn(),
    logout,
  };

  return render(
    <AuthContext.Provider value={authValue}>
      <MemoryRouter initialEntries={initialEntries}>
        <Navbar />
      </MemoryRouter>
    </AuthContext.Provider>
  );
}

describe("Navbar Component", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("1. Renderiza links para usuário autenticado incluindo configurações e perfil", () => {
    renderNavbar({ username: "alice" });

    expect(screen.getByText("Feed")).toBeInTheDocument();
    expect(screen.getByText("Explorar")).toBeInTheDocument();
    expect(screen.getByText("Buscar")).toBeInTheDocument();
    expect(screen.getByText("Salvos")).toBeInTheDocument();
    expect(screen.getByText("Configurações")).toBeInTheDocument();
    expect(screen.getByText("Perfil")).toBeInTheDocument();
    expect(screen.queryByText("Círculo")).not.toBeInTheDocument();
    expect(screen.queryByText("Pedidos")).not.toBeInTheDocument();
    expect(screen.queryByText("Sair")).not.toBeInTheDocument();
    expect(screen.getByTestId("mock-notification-bell")).toBeInTheDocument();
  });

  it("2. Não exibe botão de Sair na barra lateral (logout fica em Configurações)", () => {
    const mockLogout = vi.fn().mockResolvedValue();
    renderNavbar({ username: "alice" }, mockLogout);

    expect(screen.queryByRole("button", { name: "Sair" })).not.toBeInTheDocument();
    const settingsLinks = screen.getAllByRole("link", { name: "Configurações" });
    expect(settingsLinks.length).toBeGreaterThanOrEqual(1);
    settingsLinks.forEach((el) => expect(el).toHaveAttribute("href", "/settings"));
  });

  it("3. Renderiza botões de Entrar e Cadastrar para visitante anônimo", () => {
    renderNavbar(null);

    expect(screen.getByText("Entrar")).toBeInTheDocument();
    expect(screen.getByText("Criar conta (18+)")).toBeInTheDocument();
    expect(screen.queryByText("Pedidos")).not.toBeInTheDocument();
  });

  it("4. Exibe bolinha e contador de notificações não lidas e atualiza via evento", async () => {
    const spy = vi
      .spyOn(apiModule, "getUnreadCount")
      .mockResolvedValueOnce(14)
      .mockResolvedValueOnce(0);

    renderNavbar({ username: "alice" });

    await waitFor(() => {
      expect(screen.getByTestId("nav-notif-dot")).toBeInTheDocument();
      expect(screen.getByTestId("nav-notif-badge")).toHaveTextContent("14");
    });

    await act(async () => {
      window.dispatchEvent(new Event("spirit-notifications-updated"));
    });

    await waitFor(() => {
      expect(spy).toHaveBeenCalledTimes(2);
      expect(screen.queryByTestId("nav-notif-badge")).not.toBeInTheDocument();
      expect(screen.queryByTestId("nav-notif-dot")).not.toBeInTheDocument();
    });
  });

  it("5. Oculta botões de Entrar e Criar conta na barra superior quando na tela de login", () => {
    renderNavbar(null, vi.fn(), ["/login"]);

    expect(screen.queryByText("Entrar")).not.toBeInTheDocument();
    expect(screen.queryByText("Criar conta (18+)")).not.toBeInTheDocument();
  });
});

