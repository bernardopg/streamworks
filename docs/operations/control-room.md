# Dashboard do control-room

O dashboard HTML do pipeline é servido na raiz do control-room local
(`http://127.0.0.1:8472/`). É independente da PWA do Hub em `/app/` e da aba
Operações dessa PWA.

## Organização no browser

- **Controle:** player, biblioteca, filtros, estado operacional e perfis.
- **Fontes:** ranking de qualidade e resultados dos downloads.
- **Performance:** comparação entre execuções, alertas e regressões.
- **Histórico:** gráficos de validação, streams, falhas e logos.

As seções têm URLs próprias (`#controle`, `#fontes`, `#performance` e
`#historico`), compatíveis com recarregar, Voltar e Avançar. As listas de canais,
perfis e as tabelas usam scroll interno para não alongar a página inteira.

Em telas menores, o player e a biblioteca aparecem antes dos painéis auxiliares.
Os atalhos fixos **Buscar**, **Player** e **Lista** levam diretamente ao conteúdo,
inclusive quando outra seção está aberta. `/` abre e foca a busca; os atalhos de
playback ficam restritos à seção Controle e não capturam os botões de navegação.

## Assets e validação

Os arquivos editáveis são `src/reporting/dashboard/index.html`, `styles.css` e
`app.js`. A renderização do pipeline resolve os placeholders, embute o payload e
copia os assets para `data/dashboard/`. Esses arquivos gerados não são
versionados. Os fallbacks de [playback](../architecture/playback.md) permanecem
inalterados.

Os testes de browser executam os assets reais com um catálogo determinístico e
sem acessar streams ou o backend de produção:

```bash
cd apps/hub
npx playwright test e2e/dashboard.spec.ts
```

Cobrem navegação e histórico do browser, deep links, resize dos gráficos ao
revelar a seção, atalhos, filtros, seleção, paginação, scroll, alertas e layout
responsivo. O desenho real dos gráficos também deve ser conferido no browser;
os testes isolam a dependência de Chart.js com um dublê do contrato de resize.
