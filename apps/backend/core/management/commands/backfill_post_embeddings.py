"""
Comando de backfill retomável de PostEmbedding para posts públicos recentes (Wave 11c).

Uso no worker-feed:
    python manage.py backfill_post_embeddings --days 90 --batch-size 100
    python manage.py backfill_post_embeddings --async --batch-size 100
"""

from __future__ import annotations

from celery import current_app
from django.core.management.base import BaseCommand, CommandError

from core.services.embeddings import (
    EmbeddingsUnavailableError,
    compute_and_store_post_embedding,
    get_default_embedder,
)
from core.services.posts import list_public_post_ids_for_embedding_backfill


class Command(BaseCommand):
    help = "Gera ou enfileira PostEmbedding em lotes para posts públicos ativos."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--days",
            type=int,
            default=90,
            help="Janela em dias (0 para incluir todo o histórico).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=100,
            help="Quantidade de posts por lote.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Limite máximo total de posts a processar.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            dest="include_existing",
            help="Recalcula mesmo posts que já possuem PostEmbedding.",
        )
        parser.add_argument(
            "--async",
            action="store_true",
            dest="use_async",
            help="Enfileira tasks na fila 'feed' em vez de processar inline.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Mostra quantos posts seriam processados sem alterar dados.",
        )

    def handle(self, *args, **options) -> None:
        batch_size = int(options["batch_size"])
        if batch_size < 1:
            raise CommandError("--batch-size deve ser >= 1.")

        days = int(options["days"])
        if days < 0:
            raise CommandError("--days deve ser >= 0.")

        limit = options["limit"]
        if limit is not None and limit < 1:
            raise CommandError("--limit deve ser >= 1.")

        post_ids = list_public_post_ids_for_embedding_backfill(
            days=days if days > 0 else None,
            only_missing=not options["include_existing"],
            limit=limit,
        )

        if options["dry_run"]:
            self.stdout.write(f"Dry-run: {len(post_ids)} posts elegíveis para backfill.")
            return

        if not post_ids:
            self.stdout.write("Nenhum post elegível para backfill.")
            return

        if options["use_async"]:
            queued = 0
            for start in range(0, len(post_ids), batch_size):
                for pid in post_ids[start : start + batch_size]:
                    current_app.send_task(
                        "core.compute_post_embedding", args=[str(pid)], queue="feed"
                    )
                    queued += 1
            self.stdout.write(
                self.style.SUCCESS(f"Backfill enfileirado: {queued} tasks enviadas à fila 'feed'.")
            )
            return

        embedder = get_default_embedder()
        processed = 0
        stored = 0
        try:
            for start in range(0, len(post_ids), batch_size):
                for pid in post_ids[start : start + batch_size]:
                    if compute_and_store_post_embedding(pid, embedder=embedder):
                        stored += 1
                    processed += 1
        except EmbeddingsUnavailableError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(f"Backfill concluído: {stored}/{processed} embeddings gravados.")
        )
