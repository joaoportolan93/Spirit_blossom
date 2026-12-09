"""
Comando de verificação de disponibilidade do modelo de embeddings (Wave 11c).

Uso:
    python manage.py check_embeddings
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from core.services.embeddings import EmbeddingsUnavailableError, get_default_embedder


class Command(BaseCommand):
    help = "Carrega o modelo de embeddings e codifica uma frase de teste."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--text",
            default="Teste de inicialização de embeddings",
            help="Texto de teste usado para verificar a inferência.",
        )

    def handle(self, *args, **options) -> None:
        embedder = get_default_embedder()
        try:
            vectors = embedder.encode([options["text"]])
        except EmbeddingsUnavailableError as exc:
            raise CommandError(str(exc)) from exc

        if not vectors or len(vectors[0]) == 0:
            raise CommandError("Embedder retornou vetor vazio.")

        self.stdout.write(
            self.style.SUCCESS(f"Embeddings OK: model={embedder.model_name} dim={len(vectors[0])}")
        )
