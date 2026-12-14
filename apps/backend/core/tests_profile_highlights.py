import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from core.factories import BlockFactory, FollowFactory, PostFactory, UserFactory
from core.models import Post, ProfileHighlight, UserProfile

pytestmark = pytest.mark.django_db


def _client_for(user):
    client = APIClient()
    refresh = RefreshToken.for_user(user)
    client.cookies["access_token"] = str(refresh.access_token)
    return client


def _make_png(name="foto.png", size=(120, 90), color=(236, 72, 153)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


class TestProfileHighlightsAPI:
    def test_fixar_post_proprio_e_foto_avulsa_aparecem_no_perfil(self):
        user = UserFactory(username="ana")
        post = PostFactory(author=user, content_text="Meu post viral!")
        client = _client_for(user)

        r_post = client.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(post.id)},
            format="json",
        )
        assert r_post.status_code == status.HTTP_201_CREATED
        assert r_post.json()["kind"] == "post"
        assert r_post.json()["post"]["id"] == str(post.id)

        r_photo = client.post(
            "/api/social/highlights/",
            {
                "kind": "photo",
                "caption": "Foto no estudio",
                "image": _make_png(),
            },
            format="multipart",
        )
        assert r_photo.status_code == status.HTTP_201_CREATED
        assert r_photo.json()["kind"] == "photo"
        assert r_photo.json()["caption"] == "Foto no estudio"
        assert r_photo.json()["image_url"]

        r_prof = client.get(f"/api/social/profile/{user.username}/")
        assert r_prof.status_code == status.HTTP_200_OK
        highlights = r_prof.json()["highlights"]
        assert len(highlights) == 2
        assert highlights[0]["kind"] == "post"
        assert highlights[1]["kind"] == "photo"

    def test_limite_5_fixados_rejeita_sexto_e_libera_apos_desafixar(self):
        user = UserFactory()
        client = _client_for(user)
        posts = [PostFactory(author=user, content_text=f"Post {i}") for i in range(6)]

        created_ids = []
        for i in range(4):
            r = client.post(
                "/api/social/highlights/",
                {"kind": "post", "post_id": str(posts[i].id)},
                format="json",
            )
            assert r.status_code == status.HTTP_201_CREATED
            created_ids.append(r.json()["id"])

        r_5 = client.post(
            "/api/social/highlights/",
            {"kind": "photo", "caption": "5o item", "image": _make_png("p5.png")},
            format="multipart",
        )
        assert r_5.status_code == status.HTTP_201_CREATED
        assert ProfileHighlight.objects.filter(user=user).count() == 5

        r_6 = client.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(posts[5].id)},
            format="json",
        )
        assert r_6.status_code == status.HTTP_400_BAD_REQUEST
        assert "5" in r_6.json()["detail"]

        # Desafixar libera espaço para fixar novamente
        r_del = client.delete(f"/api/social/highlights/{created_ids[0]}/")
        assert r_del.status_code == status.HTTP_204_NO_CONTENT

        r_6_retry = client.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(posts[5].id)},
            format="json",
        )
        assert r_6_retry.status_code == status.HTTP_201_CREATED

    def test_anti_idor_duplicata_e_imagem_invalida(self):
        owner = UserFactory()
        stranger = UserFactory()
        own_post = PostFactory(author=owner)
        stranger_post = PostFactory(author=stranger)
        client_owner = _client_for(owner)
        client_stranger = _client_for(stranger)

        # Não pode fixar post de outro usuário
        r_other = client_owner.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(stranger_post.id)},
            format="json",
        )
        assert r_other.status_code == status.HTTP_400_BAD_REQUEST

        # Fixa próprio post
        r_ok = client_owner.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(own_post.id)},
            format="json",
        )
        assert r_ok.status_code == status.HTTP_201_CREATED
        hid = r_ok.json()["id"]

        # Não pode fixar duplicado
        r_dup = client_owner.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(own_post.id)},
            format="json",
        )
        assert r_dup.status_code == status.HTTP_400_BAD_REQUEST

        # Estranho não pode desafixar highlight do dono
        r_idor_del = client_stranger.delete(f"/api/social/highlights/{hid}/")
        assert r_idor_del.status_code == status.HTTP_404_NOT_FOUND

        # SVG malicioso é rejeitado
        svg_file = SimpleUploadedFile(
            "xss.svg", b"<svg onload=alert(1)/>", content_type="image/svg+xml"
        )
        r_svg = client_owner.post(
            "/api/social/highlights/",
            {"kind": "photo", "image": svg_file},
            format="multipart",
        )
        assert r_svg.status_code == status.HTTP_400_BAD_REQUEST

    def test_privacidade_bloqueio_e_visibilidade_dos_highlights(self):
        owner = UserFactory(username="privado")
        visitor = UserFactory()
        blocked = UserFactory()
        BlockFactory(blocker=owner, blocked=blocked)

        prof = UserProfile.objects.get(user=owner)
        prof.is_private = True
        prof.save(update_fields=["is_private"])

        p_pub = PostFactory(author=owner, visibility=Post.Visibility.PUBLIC)
        p_circle = PostFactory(author=owner, visibility=Post.Visibility.CIRCLE)
        p_hidden = PostFactory(author=owner, visibility=Post.Visibility.PUBLIC)
        p_expired = PostFactory(
            author=owner,
            visibility=Post.Visibility.PUBLIC,
            expires_at=timezone.now() - timezone.timedelta(hours=1),
        )

        client_owner = _client_for(owner)
        for p in (p_pub, p_circle, p_hidden):
            assert (
                client_owner.post(
                    "/api/social/highlights/",
                    {"kind": "post", "post_id": str(p.id)},
                    format="json",
                ).status_code
                == status.HTTP_201_CREATED
            )

        # Post expirado não pode ser fixado
        r_exp = client_owner.post(
            "/api/social/highlights/",
            {"kind": "post", "post_id": str(p_expired.id)},
            format="json",
        )
        assert r_exp.status_code == status.HTTP_400_BAD_REQUEST

        Post.objects.filter(pk=p_hidden.pk).update(is_hidden=True)

        # Visitante sem seguimento não vê highlights de perfil privado
        client_vis = _client_for(visitor)
        r_vis_locked = client_vis.get(f"/api/social/profile/{owner.username}/")
        assert r_vis_locked.status_code == status.HTTP_200_OK
        assert r_vis_locked.json()["highlights"] == []

        # Usuário bloqueado toma 404
        assert _client_for(blocked).get(f"/api/social/profile/{owner.username}/").status_code == 404

        # Seguidor ativo (fora do círculo) vê apenas p_pub (nem circle nem is_hidden)
        FollowFactory(follower=visitor, followed=owner, status="active", is_close_friend=False)
        r_vis_follow = client_vis.get(f"/api/social/profile/{owner.username}/")
        vis_ids = [h["post"]["id"] for h in r_vis_follow.json()["highlights"]]
        assert vis_ids == [str(p_pub.id)]

        # Anônimo toma 401
        assert APIClient().post("/api/social/highlights/", {}, format="json").status_code == 401

    def test_entrega_protegida_da_foto_do_highlight(self, settings, tmp_path):
        settings.MEDIA_ROOT = tmp_path
        owner = UserFactory(username="fotografa")
        viewer = UserFactory()
        blocked = UserFactory()
        BlockFactory(blocker=owner, blocked=blocked)

        prof = UserProfile.objects.get(user=owner)
        prof.is_private = True
        prof.save(update_fields=["is_private"])

        r_photo = _client_for(owner).post(
            "/api/social/highlights/",
            {"kind": "photo", "caption": "Capa", "image": _make_png("capa.png")},
            format="multipart",
        )
        assert r_photo.status_code == status.HTTP_201_CREATED
        image_url = r_photo.json()["image_url"]
        assert "/api/media/profile_highlights/" in image_url

        media_path = image_url.split("http://testserver", 1)[-1]
        assert _client_for(owner).get(media_path).status_code == 200
        assert _client_for(viewer).get(media_path).status_code == 404
        assert _client_for(blocked).get(media_path).status_code == 404

        FollowFactory(follower=viewer, followed=owner, status="active")
        assert _client_for(viewer).get(media_path).status_code == 200
