# AGENTS.md — Regras do repositório

Consulte as regras completas do projeto em [agents/AGENTS.md](agents/AGENTS.md) e o resumo em [CONTEXT.md](CONTEXT.md).

## Regras operacionais obrigatórias

1. **Mapa pré-edição ("Antes → Arquivos → Depois")**: antes de alterar modelos, APIs, serviços ou interfaces, inspecione o estado atual, liste os arquivos impactados e apresente o plano objetivo da mudança antes de editar.
2. **Fronteiras de módulos**: preserve a arquitetura em camadas verificada no CI:
   - Backend: `apps/backend/architecture_boundaries.toml` (verificado por `python scripts/check_architecture_boundaries.py`).
   - Frontend: regras `no-restricted-imports` em `apps/frontend/.eslintrc.cjs` (`config → utils → services → hooks → components → layouts → pages`).
3. **Design-first para UI nova**: para novas telas ou redesenhos, use a skill `.agents/skills/figma-first-ui/SKILL.md` (3 variações + Antes/Depois no Figma MCP antes de editar `.jsx`).
4. **Validação externa (Client Agent)**: para mudanças em fluxos de usuário, valide a aplicação rodando fora do código com a skill `.agents/skills/client-agent-qa/SKILL.md` (subagente `browser` contra `http://localhost:8000` ou `http://localhost:5173`).
5. **Versionamento por tags**: marque cada wave/marco verde com tag Git anotada (`vX.Y.Z-waveN`) e nunca declare algo funcional sem executar a verificação correspondente.
