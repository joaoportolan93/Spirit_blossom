import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { AuthContext } from "../hooks/useAuth";
import { Profile } from "../pages/Profile";
import { Settings } from "../pages/Settings";
import { ProfileStats } from "../components/profile/ProfileStats";
import { ProfileStickyHeader } from "../components/profile/ProfileStickyHeader";
import { FollowersModal } from "../components/profile/FollowersModal";
import { EditProfileModal } from "../components/profile/EditProfileModal";
import { SettingsAccount } from "../pages/settings/SettingsAccount";
import { api } from "../services/api";
import "../i18n";

function renderWithAuth(ui, { user = { username: "me" }, route = "/profile", logout = vi.fn(), setUser = vi.fn() } = {}) {
  return render(
    <AuthContext.Provider value={{ user, loading: false, login: vi.fn(), logout, setUser }}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </AuthContext.Provider>
  );
}

describe("Wave 10 — Profile Direção A & Settings Direção C", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    global.URL.createObjectURL = vi.fn(() => "blob:http://localhost/preview-wave10");
  });

  it("1. ProfileStats abre callbacks de seguidores e seguindo quando habilitado", () => {
    const onOpenFollowers = vi.fn();
    const onOpenFollowing = vi.fn();

    render(
      <ProfileStats
        postsCount={12}
        followersCount={48}
        followingCount={9}
        canOpenConnections
        onOpenFollowers={onOpenFollowers}
        onOpenFollowing={onOpenFollowing}
      />
    );

    fireEvent.click(screen.getByTestId("profile-stat-followers"));
    fireEvent.click(screen.getByTestId("profile-stat-following"));
    expect(onOpenFollowers).toHaveBeenCalledTimes(1);
    expect(onOpenFollowing).toHaveBeenCalledTimes(1);
  });

  it("2. FollowersModal carrega seguidores, alterna para seguindo, filtra por busca e fecha", async () => {
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url.includes("/followers/")) {
        return Promise.resolve({
          data: {
            results: [
              { id: "u1", username: "ana", display_name: "Ana Clara", bio: "Foto", is_following: true, is_self: false },
              { id: "u2", username: "bruno", display_name: "Bruno", bio: "", is_following: false, is_self: false },
            ],
            next_cursor: null,
          },
        });
      }
      if (url.includes("/following/")) {
        return Promise.resolve({
          data: {
            results: [
              { id: "u3", username: "carol", display_name: "Carol", bio: "", is_following: true, is_self: false },
            ],
            next_cursor: null,
          },
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });

    const onClose = vi.fn();
    renderWithAuth(
      <FollowersModal open onClose={onClose} username="me" initialTab="followers" />
    );

    await waitFor(() => {
      expect(screen.getByTestId("connection-item-ana")).toBeInTheDocument();
      expect(screen.getByTestId("connection-item-bruno")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByTestId("followers-modal-search"), { target: { value: "ana" } });
    expect(screen.getByTestId("connection-item-ana")).toBeInTheDocument();
    expect(screen.queryByTestId("connection-item-bruno")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("modal-tab-following"));
    await waitFor(() => {
      expect(screen.getByTestId("connection-item-carol")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("followers-modal-close"));
    expect(onClose).toHaveBeenCalled();
  });

  it("3. EditProfileModal envia banner/avatar/campos e atualiza perfil", async () => {
    const patchSpy = vi.spyOn(api, "patch").mockResolvedValue({
      data: {
        username: "me2",
        display_name: "Ana Nova",
        bio: "Bio nova",
        avatar: "/media/avatars/new.jpg",
        banner: "/media/banners/new.jpg",
      },
    });
    const onUpdated = vi.fn();
    const onClose = vi.fn();
    const setUser = vi.fn();

    renderWithAuth(
      <EditProfileModal
        open
        onClose={onClose}
        onUpdated={onUpdated}
        profile={{
          username: "me",
          display_name: "Ana",
          bio: "Bio",
          avatar: null,
          banner: null,
        }}
      />,
      { setUser }
    );

    const bannerFile = new File(["img"], "capa.png", { type: "image/png" });
    fireEvent.change(screen.getByTestId("edit-modal-banner-input"), {
      target: { files: [bannerFile] },
    });
    expect(screen.getByTestId("edit-modal-banner-preview")).toHaveAttribute(
      "src",
      "blob:http://localhost/preview-wave10"
    );

    fireEvent.change(screen.getByTestId("edit-modal-display-name"), {
      target: { value: "Ana Nova" },
    });
    fireEvent.click(screen.getByTestId("edit-modal-save-btn"));

    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith(
        "/api/users/settings/",
        expect.any(FormData),
        expect.any(Object)
      );
      expect(setUser).toHaveBeenCalled();
      expect(onUpdated).toHaveBeenCalled();
      expect(onClose).toHaveBeenCalled();
    });
  });

  it("4. Profile carrega banner, data Membro desde e abas Mídia, Salvos e Editar perfil", async () => {
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url === "/api/social/profile/me/") {
        return Promise.resolve({
          data: {
            id: "u-me",
            username: "me",
            display_name: "Ana Clara",
            bio: "Minimalismo",
            avatar: null,
            banner: "/media/banners/hero.jpg",
            created_at: "2026-11-01T12:00:00Z",
            posts_count: 1,
            followers_count: 2,
            following_count: 3,
            show_likes_tab: true,
            posts: [],
          },
        });
      }
      if (url === "/api/social/profile/me/media/") {
        return Promise.resolve({
          data: [
            {
              id: "post-media-1",
              content_text: "Foto urbana",
              created_at: "2026-11-10T10:00:00Z",
              author: { username: "me", display_name: "Ana Clara" },
              likes_count: 0,
              comments_count: 0,
              bookmarks_count: 0,
            },
          ],
        });
      }
      if (url === "/api/posts/bookmarks/") {
        return Promise.resolve({
          data: [
            {
              id: "post-saved-1",
              content_text: "Post salvo favorito",
              created_at: "2026-11-12T10:00:00Z",
              author: { username: "other", display_name: "Outro" },
              likes_count: 1,
              comments_count: 0,
              bookmarks_count: 1,
            },
          ],
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });

    renderWithAuth(
      <Routes>
        <Route path="/profile" element={<Profile />} />
      </Routes>,
      { route: "/profile" }
    );

    await waitFor(() => {
      expect(screen.getByTestId("profile-banner-img")).toBeInTheDocument();
      expect(screen.getByText(/Membro desde/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("tab-media"));
    await waitFor(() => {
      expect(screen.getByText("Foto urbana")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("tab-saved"));
    await waitFor(() => {
      expect(screen.getByText("Post salvo favorito")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("edit-profile-btn"));
    expect(screen.getByTestId("edit-profile-modal")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("profile-stat-followers"));
    expect(screen.getByTestId("followers-modal")).toBeInTheDocument();
  });

  it("5. Settings exibe botão de sair e menu completo de 7 categorias", async () => {
    const logout = vi.fn().mockResolvedValue(undefined);
    renderWithAuth(
      <Routes>
        <Route path="/settings" element={<Settings />}>
          <Route path="account" element={<div>Conteúdo Conta</div>} />
        </Route>
      </Routes>,
      { route: "/settings/account", logout }
    );

    expect(screen.getByRole("link", { name: "Círculo de amigos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Contas bloqueadas" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Contas silenciadas" })).toBeInTheDocument();
    expect(screen.getByTestId("settings-mobile-categories-btn")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("settings-logout-btn"));
    await waitFor(() => {
      expect(logout).toHaveBeenCalledTimes(1);
    });
  });

  it("6. ProfileStickyHeader renderiza estados próprio e de terceiro", () => {
    const onEdit = vi.fn();
    const { rerender, container } = renderWithAuth(
      <ProfileStickyHeader visible={false} profile={{ username: "ana" }} isOwnProfile onEditClick={onEdit} />
    );
    expect(container.firstChild).toBeNull();

    rerender(
      <AuthContext.Provider value={{ user: { username: "ana" }, loading: false, logout: vi.fn() }}>
        <MemoryRouter>
          <ProfileStickyHeader
            visible
            profile={{ username: "ana", display_name: "Ana", avatar: "/a.jpg" }}
            isOwnProfile
            onEditClick={onEdit}
          />
        </MemoryRouter>
      </AuthContext.Provider>
    );
    fireEvent.click(screen.getByText("Editar perfil"));
    expect(onEdit).toHaveBeenCalledTimes(1);

    rerender(
      <AuthContext.Provider value={{ user: { username: "me" }, loading: false, logout: vi.fn() }}>
        <MemoryRouter>
          <ProfileStickyHeader
            visible
            profile={{ username: "bob", is_following: false }}
            isOwnProfile={false}
            onFollowToggle={vi.fn()}
          />
        </MemoryRouter>
      </AuthContext.Provider>
    );
    expect(screen.getByTestId("follow-button")).toBeInTheDocument();
  });

  it("7. FollowersModal suporta carregar mais, erro 403 e fechar com Escape", async () => {
    vi.spyOn(api, "get")
      .mockResolvedValueOnce({
        data: {
          results: [{ id: "u1", username: "first", is_private: true, is_self: false }],
          next_cursor: "cur-1",
        },
      })
      .mockResolvedValueOnce({
        data: {
          results: [{ id: "u2", username: "second", is_self: true }],
          next_cursor: null,
        },
      });

    const onClose = vi.fn();
    renderWithAuth(<FollowersModal open onClose={onClose} username="me" initialTab="followers" />);

    await waitFor(() => {
      expect(screen.getByTestId("connection-item-first")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("Carregar mais"));
    await waitFor(() => {
      expect(screen.getByTestId("connection-item-second")).toBeInTheDocument();
    });

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();

    const err = new Error("Forbidden");
    err.response = { status: 403 };
    vi.spyOn(api, "get").mockRejectedValueOnce(err);
    renderWithAuth(<FollowersModal open onClose={onClose} username="priv" initialTab="following" />);
    await waitFor(() => {
      expect(screen.getByText(/Conta privada/i)).toBeInTheDocument();
    });
  });

  it("8. EditProfileModal altera/remove avatar e banner e trata erro", async () => {
    const err = new Error("Bad");
    err.response = { data: { banner: ["Banner inválido"] } };
    vi.spyOn(api, "patch").mockRejectedValueOnce(err);

    const onClose = vi.fn();
    renderWithAuth(
      <EditProfileModal
        open
        onClose={onClose}
        profile={{
          username: "me",
          display_name: "Ana",
          bio: "Bio",
          avatar: "/a.jpg",
          banner: "/b.jpg",
        }}
      />
    );

    fireEvent.click(screen.getByText("Remover capa"));
    fireEvent.click(screen.getByText("Remover foto"));
    const avatarFile = new File(["av"], "av.png", { type: "image/png" });
    fireEvent.change(screen.getByTestId("edit-modal-avatar-input"), { target: { files: [avatarFile] } });
    fireEvent.change(screen.getByTestId("edit-modal-username"), { target: { value: "me2" } });
    fireEvent.change(screen.getByTestId("edit-modal-bio"), { target: { value: "Nova bio" } });

    fireEvent.click(screen.getByTestId("edit-modal-save-btn"));
    await waitFor(() => {
      expect(screen.getByText("Banner inválido")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("edit-profile-modal"));
    expect(onClose).toHaveBeenCalled();
  });

  it("9. Settings alterna menu mobile e SettingsAccount faz upload/remoção de capa", async () => {
    vi.spyOn(api, "get").mockResolvedValue({
      data: { username: "me", display_name: "Me", bio: "", avatar: null, banner: "/b.jpg" },
    });
    const patchSpy = vi.spyOn(api, "patch").mockResolvedValue({
      data: { username: "me", display_name: "Me", bio: "", avatar: null, banner: null },
    });

    renderWithAuth(
      <Routes>
        <Route path="/settings" element={<Settings />}>
          <Route path="account" element={<SettingsAccount />} />
        </Route>
      </Routes>,
      { route: "/settings/account" }
    );

    fireEvent.click(screen.getByTestId("settings-mobile-categories-btn"));
    fireEvent.click(screen.getByRole("link", { name: "Conta" }));

    await waitFor(() => {
      expect(screen.getByTestId("banner-preview-img")).toBeInTheDocument();
    });

    const bannerFile = new File(["b"], "banner.png", { type: "image/png" });
    fireEvent.change(screen.getByTestId("banner-upload-input"), { target: { files: [bannerFile] } });
    fireEvent.click(screen.getByTestId("remove-banner-btn"));
    fireEvent.submit(screen.getByTestId("save-profile-btn").closest("form"));

    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalled();
    });
  });

  it("10. Profile exibe estado bloqueado para conta privada e alterna menu sticky no scroll", async () => {
    vi.spyOn(api, "get").mockResolvedValue({
      data: {
        id: "u-priv",
        username: "privada",
        is_private: true,
        is_following: false,
        posts_count: 0,
        followers_count: 0,
        following_count: 0,
        posts: [],
      },
    });

    renderWithAuth(
      <Routes>
        <Route path="/profile/:username" element={<Profile />} />
      </Routes>,
      { route: "/profile/privada" }
    );

    await waitFor(() => {
      expect(screen.getByText("Esta conta é privada")).toBeInTheDocument();
    });

    Object.defineProperty(window, "scrollY", { value: 300, writable: true });
    fireEvent.scroll(window);
    expect(screen.getByTestId("profile-sticky-header")).toBeInTheDocument();
  });

  it("11. Profile trata 404, estados vazios de Mídia/Salvos, atalho Settings e ProfileStats bloqueado", async () => {
    renderWithAuth(<ProfileStats canOpenConnections={false} />);
    expect(screen.getByTestId("profile-stat-followers")).toBeDisabled();

    const err404 = new Error("Not found");
    err404.response = { status: 404 };
    vi.spyOn(api, "get").mockRejectedValueOnce(err404);
    const { unmount } = renderWithAuth(
      <Routes>
        <Route path="/profile/:username" element={<Profile />} />
        <Route path="/" element={<div>Inicio</div>} />
      </Routes>,
      { route: "/profile/inexistente" }
    );
    await waitFor(() => {
      expect(screen.getByText("Perfil não encontrado.")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("Voltar ao início"));
    expect(screen.getByText("Inicio")).toBeInTheDocument();
    unmount();

    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url === "/api/social/profile/me/") {
        return Promise.resolve({
          data: { id: "u-me", username: "me", show_likes_tab: true, posts: [] },
        });
      }
      return Promise.resolve({ data: [] });
    });

    renderWithAuth(
      <Routes>
        <Route path="/profile" element={<Profile />} />
        <Route path="/settings" element={<div>Cfg</div>} />
      </Routes>,
      { route: "/profile" }
    );

    await waitFor(() => expect(screen.getByTestId("tab-media")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("tab-media"));
    await waitFor(() => {
      expect(screen.getByText("Nenhuma publicação com mídia ainda.")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("tab-saved"));
    await waitFor(() => {
      expect(screen.getByText("Nenhuma publicação salva ainda.")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("tab-posts"));
    expect(screen.getByTestId("tab-posts")).toHaveClass("text-white");
  });

  it("12. SettingsAppearance faz rollback em erro de salvamento e EditProfileModal fecha com Escape", async () => {
    const { SettingsAppearance } = await import("../pages/settings/SettingsAppearance");
    vi.spyOn(api, "get").mockResolvedValueOnce({ data: { theme: "dark", language: "pt-BR" } });
    vi.spyOn(api, "patch").mockRejectedValueOnce(new Error("fail"));

    renderWithAuth(<SettingsAppearance />);
    fireEvent.click(screen.getByTestId("theme-light-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("appearance-error")).toBeInTheDocument();
    });

    const onClose = vi.fn();
    renderWithAuth(
      <EditProfileModal
        open
        onClose={onClose}
        profile={{ username: "me", display_name: "", bio: "" }}
      />
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });

  it("13. TrendingTopicsCard renderiza hashtags reais e oculta quando vazio", async () => {
    const { TrendingTopicsCard } = await import("../components/TrendingTopicsCard");
    vi.spyOn(api, "get").mockResolvedValueOnce({
      data: {
        results: [
          { name: "design", posts_count: 14 },
          { name: "minimal", posts_count: 5 },
        ],
      },
    });

    const { unmount } = renderWithAuth(<TrendingTopicsCard limit={6} />);
    await waitFor(() => {
      expect(screen.getByTestId("trending-topics-card")).toBeInTheDocument();
      expect(screen.getByTestId("sidebar-trending-tag-design")).toHaveAttribute(
        "href",
        "/explore?hashtag=design"
      );
    });
    unmount();

    vi.spyOn(api, "get").mockResolvedValueOnce({ data: { results: [] } });
    const { container } = renderWithAuth(<TrendingTopicsCard limit={6} />);
    await waitFor(() => {
      expect(container.querySelector('[data-testid="trending-topics-card"]')).toBeNull();
    });
  });

  it("14. SettingsPrivacy omite Acesso Rápido e mostra aviso temporário ao ativar conta privada", async () => {
    const { SettingsPrivacy } = await import("../pages/settings/SettingsPrivacy");
    vi.spyOn(api, "get").mockResolvedValue({
      data: { is_private: false, show_likes_tab: true },
    });
    vi.spyOn(api, "patch").mockResolvedValue({ data: { is_private: true } });

    renderWithAuth(<SettingsPrivacy />);
    await waitFor(() => expect(screen.getByTestId("private-account-toggle")).toBeInTheDocument());

    expect(screen.queryByText(/Acesso rápido/i)).toBeNull();
    expect(screen.queryByTestId("private-account-notice")).toBeNull();

    fireEvent.click(screen.getByTestId("private-account-toggle"));
    await waitFor(() => {
      expect(screen.getByTestId("private-account-notice")).toBeInTheDocument();
    });
  });
});
