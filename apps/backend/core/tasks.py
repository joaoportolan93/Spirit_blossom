"""
Tarefas Celery do core.
"""

import logging

from celery import shared_task
from django.core.management import call_command

logger = logging.getLogger(__name__)
_missing_embeddings_logged = False


@shared_task(name="core.flush_expired_tokens")
def flush_expired_tokens():
    """Remove tokens expirados da blacklist do SimpleJWT (tabela Postgres)."""
    call_command("flushexpiredtokens")


@shared_task(
    name="core.send_push_notification",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def send_push_notification_task(
    self,
    notification_id: int,
    *,
    title: str,
    body: str,
    data: dict | None = None,
):
    """
    Envia push notification assíncrono para todos os dispositivos ativos do
    destinatário de uma notificação.

    Disparado exclusivamente via transaction.on_commit() após criação de
    notificação — garante que o banco commitou antes de qualquer envio FCM.
    """
    try:
        from core.models import Notification, PushDevice
        from core.services.push import send_push_notification

        try:
            notification = Notification.objects.select_related("recipient").get(pk=notification_id)
        except Notification.DoesNotExist:
            logger.warning("Notificação %s não encontrada para push.", notification_id)
            return

        tokens = list(
            PushDevice.objects.filter(
                user=notification.recipient,
                is_active=True,
            ).values_list("token", flat=True)
        )

        if not tokens:
            return

        result = send_push_notification(
            tokens=tokens,
            title=title,
            body=body,
            data=data or {},
        )
        logger.info(
            "Push enviado: notif=%s sent=%d removed=%d",
            notification_id,
            result["sent"],
            len(result["removed_tokens"]),
        )

    except Exception as exc:
        logger.error("Erro na task push %s: %s", notification_id, exc)
        raise self.retry(exc=exc)


@shared_task(name="core.expire_temporary_bans")
def expire_temporary_bans_task():
    """Restaura usuários cuja suspensão temporária já expirou."""
    from core.services.user_lifecycle import expire_temporary_bans

    restored = expire_temporary_bans()
    logger.info("Suspensões temporárias expiradas restauradas: %d", restored)
    return restored


@shared_task(name="core.purge_expired_banned_accounts")
def purge_expired_banned_accounts_task(dry_run: bool | None = None):
    """Expurgo periódico de contas banidas após prazo de recurso (Onda 8)."""
    from core.services.user_lifecycle import purge_expired_banned_accounts

    results = purge_expired_banned_accounts(dry_run=dry_run)
    logger.info("Expurgo de contas banidas processado: %d registros", len(results))
    return len(results)


# ---------------------------------------------------------------------------
# Onda 9 — Limpeza de posts efêmeros expirados
# ---------------------------------------------------------------------------


@shared_task(name="core.cleanup_expired_ephemeral_posts")
def cleanup_expired_ephemeral_posts():
    """
    Remove em lote posts efêmeros expirados (expires_at <= now) e seus arquivos físicos.
    Executada a cada hora pelo Celery Beat. Delega ao service para cumprir ADR-N2/N21.
    """
    from core.services.posts import purge_expired_ephemeral_posts

    deleted_count = purge_expired_ephemeral_posts()
    if deleted_count:
        logger.info(
            "cleanup_expired_ephemeral_posts: %d posts efêmeros expirados removidos.", deleted_count
        )
    return deleted_count


# ---------------------------------------------------------------------------
# Wave 11c — Embeddings semânticos e retenção de sinais do feed (90d)
# ---------------------------------------------------------------------------


@shared_task(
    name="core.compute_post_embedding",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def compute_post_embedding(self, post_id: str) -> bool:
    """
    Calcula e persiste o `PostEmbedding` de uma publicação pública na fila `feed`.
    Se as dependências opcionais de embeddings (`torch`/`sentence-transformers`) não
    estiverem instaladas no ambiente, ignora de forma graciosa retornando False.
    """
    from core.services.embeddings import (
        EmbeddingsUnavailableError,
        compute_and_store_post_embedding,
    )

    try:
        return compute_and_store_post_embedding(post_id)
    except EmbeddingsUnavailableError:
        global _missing_embeddings_logged
        if not _missing_embeddings_logged:
            _missing_embeddings_logged = True
            logger.error(
                "Dependências de embeddings (torch/sentence-transformers) ausentes no worker; "
                "verifique INSTALL_EMBEDDINGS=true no worker-feed (post=%s).",
                post_id,
            )
        else:
            logger.warning(
                "compute_post_embedding ignorada por dependências ausentes (post=%s).",
                post_id,
            )
        return False
    except Exception as exc:
        logger.error("Erro na task compute_post_embedding post=%s: %s", post_id, exc)
        raise self.retry(exc=exc)


@shared_task(name="core.cleanup_old_feed_signals")
def cleanup_old_feed_signals() -> int:
    """
    Remove impressões de feed (`PostImpression`) com mais de 90 dias, preservando
    feedbacks explícitos do usuário. Executada diariamente pelo Celery Beat.
    """
    from core.services.feed import purge_old_feed_impressions

    deleted_count = purge_old_feed_impressions(retention_days=90)
    if deleted_count:
        logger.info(
            "cleanup_old_feed_signals: %d impressões > 90d removidas.",
            deleted_count,
        )
    return deleted_count
