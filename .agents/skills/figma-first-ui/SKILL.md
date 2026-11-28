---
name: figma-first-ui
description: >-
  Iterate new screens, modals, or UI redesigns in Figma via MCP
  (3 visual directions + Before/After comparison) before writing React/JSX code.
  Use before implementing new frontend views or layout changes in apps/frontend/src.
---

# Figma-First UI Iteration

Prototipa e valida decisões visuais no Figma via MCP antes de gastar ciclos de build, testes e contexto editando código React.

## Tokens e contexto do projeto

Antes de criar qualquer frame no Figma, leia os arquivos de design do repositório:
- Temas (`dark`, `light`, `oled`) e variáveis CSS (`--bg-primary`, `--bg-secondary`, `--bg-elevated`, `--text-primary`, `--text-secondary`, `--border-color`, `--accent-color: #ec4899`): [apps/frontend/src/index.css](../../../apps/frontend/src/index.css)
- Configuração Tailwind: [apps/frontend/tailwind.config.js](../../../apps/frontend/tailwind.config.js)
- Constantes de marca (`APP_NAME` configurável, nunca literal fixo): [apps/frontend/src/config/brand.js](../../../apps/frontend/src/config/brand.js)

## Fluxo obrigatório

1. **Alinhe o estado atual ("Antes")**:
   - Carregue as skills `figma-generate-design` e `figma-use` antes de chamar ferramentas de escrita no Figma.
   - Documente em um frame do Figma como a tela/fluxo existe hoje (ou a referência base em layout de 3 colunas).
2. **Gere 3 direções visuais ("Depois")**:
   - Crie 3 alternativas visuais distintas (ex.: compacta, imersiva, clássica) nos temas suportados (`dark` e `light`) com textos reais em `pt-BR`.
   - Apresente o comparativo **Antes vs. Depois** ao usuário no Figma para escolha da direção.
3. **Trava de implementação**:
   - **Não** crie nem edite arquivos em `apps/frontend/src/` enquanto a direção visual não estiver aprovada.
4. **Conversão para código**:
   - Após aprovação, carregue a skill `figma-design-to-code`.
   - Implemente respeitando as fronteiras de camada de [apps/frontend/.eslintrc.cjs](../../../apps/frontend/.eslintrc.cjs) (`config → utils → services → hooks → components → layouts → pages`).
   - Adicione todas as strings nas chaves de tradução `apps/frontend/src/locales/pt-BR.json` e `apps/frontend/src/locales/en.json`.
   - Verifique com `npm run lint`, `npm test` e `npm run build` em `apps/frontend/`.
