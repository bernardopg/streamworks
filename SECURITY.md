# Política de Segurança

## Versões suportadas

| Versão | Suporte de segurança |
| --- | --- |
| Release estável mais recente | Sim |
| Branch padrão | Melhor esforço até a próxima release |
| Releases anteriores | Não |

## Relatar uma vulnerabilidade

Não publique vulnerabilidades em issues, discussões ou pull requests
públicos. Use o relato privado do GitHub:
[Security → Report a vulnerability](https://github.com/bernardopg/streamworks/security/advisories/new).
O relato fica visível só para o mantenedor até a divulgação coordenada. Se não
puder usar o GitHub, envie o relato para
[bernardopgomes@hotmail.com](mailto:bernardopgomes@hotmail.com) com o assunto
`[StreamWorks Security]`.

O relatório deve conter, quando possível:

- versão, commit e plataforma afetados;
- impacto e cenário de ameaça;
- passos mínimos para reprodução ou prova de conceito segura;
- mitigação conhecida;
- forma segura de contato para acompanhamento.

O mantenedor buscará confirmar o recebimento em até cinco dias úteis e
informar a avaliação inicial em até dez dias úteis. O prazo de correção depende
da gravidade e da complexidade. A divulgação pública será coordenada após uma
correção ou mitigação estar disponível.

Não acesse dados de terceiros, não interrompa serviços e não faça testes que
causem degradação. Relatórios de boa-fé que respeitem estas condições são
bem-vindos.

## Controles automáticos

Todo pull request passa por varredura de segredos (TruffleHog em cada commit
novo e Gitleaks na árvore), análise dos workflows (zizmor e actionlint), SAST
(CodeQL para Python, TypeScript/JavaScript, Kotlin e workflows), auditoria de
dependências (pip-audit, bun audit, OSV-Scanner, Trivy e dependency review) e
pelo gate de testes. As dependências Python distribuídas instalam só por hash,
as actions são pinadas por commit e as imagens por digest. O secret scanning
com push protection, os alertas do Dependabot e o OpenSSF Scorecard ficam
ligados no repositório. Detalhes em
[CI/CD e releases](docs/ci-cd-release.md#segurança-no-gate).
