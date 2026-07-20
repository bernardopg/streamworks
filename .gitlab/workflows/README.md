# Workflows GitLab

O arquivo `/.gitlab-ci.yml` é apenas o entrypoint exigido pelo GitLab. Os jobs
ficam separados por responsabilidade:

- `base.yml`: templates, caches e regras comuns;
- `quality.yml`: metadados, lint e typecheck;
- `tests.yml`: Python, unitários do Hub, smokes Web/Electron e Android;
- `security.yml`: auditoria de dependências, Trivy, SAST e segredos;
- `dependencies.yml`: atualização semanal pelo Renovate;
- `build.yml`: build e matriz de pacotes;
- `release.yml`: gate final, release privada e espelho binário público;
- `aur.yml`: atualização serializada de `streamworks-bin` no AUR.

Mudanças em qualquer módulo devem ser validadas pelo CI Lint do GitLab antes do
merge. Releases são disparados somente por tags SemVer protegidas (`vX.Y.Z`).
