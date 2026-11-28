---
name: client-agent-qa
description: >-
  Validate user flows end-to-end from outside the codebase using a blind
  client agent against the running stack (Docker Compose or local dev servers) via the
  browser subagent. Use after implementing user-facing features or before tagging a wave.
---

# Client Agent QA (Validação Externa)

Valida a aplicação como usuário real em ambiente isolado da implementação, evitando o viés de "quem escreveu o código validar com os próprios testes".

## Pré-requisitos

1. Confirme se há stack rodando ou suba o ambiente E2E local com `.env` configurado:
   ```powershell
   docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.e2e.yml up -d --wait
   docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.e2e.yml exec -T backend python manage.py migrate
   ```
   (Ou use os servidores locais de desenvolvimento em `http://localhost:5173` + backend em `http://localhost:8000`.)

## Procedimento em loop

1. **Invoque o subagente `browser` com prompt cego**:
   - **Não** envie nomes de componentes, seletores internos ou código-fonte no prompt do subagente.
   - Passe apenas: URL alvo (`http://localhost:8000` ou `http://localhost:5173`), objetivo funcional da jornada e conta/dados de teste a cadastrar na hora.
2. **Jornadas mínimas de verificação**:
   - Cadastro/login (validação de idade 18+ e termos).
   - Criação de post (texto, múltiplas mídias ou modo efêmero) e visualização no feed.
   - Interações sociais: seguir/deixar de seguir, curtir, comentar, notificações.
   - Checagem visual nos temas `light`, `dark` e `oled`, em desktop e viewport mobile.
3. **Critérios de aceite ("Linha de chegada")**:
   - Zero erros não tratados no console do navegador ou requisições `5xx` / `4xx` inesperadas na rede.
   - Imagens protegidas carregam com autenticação sem vazar acesso anônimo.
   - Fluxos concluem sem travamentos visuais ou overflow de layout.
4. **Loop de correção**:
   - Se o subagente `browser` reportar falha, reproduza e corrija o bug no código, reinicie/rebuild o serviço alterado e reenvie o **mesmo cenário cego** via `send_message` até aprovação completa.
   - Promova fluxos críticos estabilizados para [apps/frontend/e2e/flow.spec.js](../../../apps/frontend/e2e/flow.spec.js).
