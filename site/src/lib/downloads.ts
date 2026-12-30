import { REPO_URL } from "./site.ts";

// Arquivos publicados em cada release do GitHub (ver .github/workflows/release.yml).
// Os nomes seguem a versão do CHANGELOG.md, a mesma que o release usa na tag.

export interface Download {
  platform: string;
  label: string;
  /** HTML curto: pode ter <code>. */
  detail: string;
  file: string;
  url: string;
  primary?: boolean;
}

export const releaseUrl = (version?: string): string =>
  version ? `${REPO_URL}/releases/tag/v${version}` : `${REPO_URL}/releases/latest`;

export function downloads(version: string): Download[] {
  const items: Omit<Download, "url">[] = [
    {
      platform: "Linux",
      label: "AppImage",
      detail: "Portátil, roda em qualquer distro x86_64",
      file: `StreamWorks-Hub-${version}-x86_64.AppImage`,
      primary: true,
    },
    { platform: "Linux", label: ".deb", detail: "Debian, Ubuntu, Mint, Pop!_OS", file: `StreamWorks-Hub-${version}-amd64.deb` },
    { platform: "Linux", label: ".rpm", detail: "Fedora, openSUSE, RHEL", file: `StreamWorks-Hub-${version}-x86_64.rpm` },
    {
      platform: "Linux",
      label: ".pacman",
      detail: "Arch Linux (ou <code>yay -S streamworks-bin</code>)",
      file: `StreamWorks-Hub-${version}-x64.pacman`,
    },
    {
      platform: "Android",
      label: "APK",
      detail: "Celular, tablet e Android TV",
      file: `StreamWorks-Android-${version}.apk`,
      primary: true,
    },
    { platform: "Verificação", label: "SHA256SUMS", detail: "Somas assinadas com a chave de release", file: "SHA256SUMS" },
  ];
  // A 1.29.0 foi a última versão sem os dois artefatos da Samsung.
  const [major, minor, patch] = version.split(".").map(Number);
  if (major > 1 || (major === 1 && (minor > 29 || (minor === 29 && patch > 0)))) {
    items.push(
      {
        platform: "Samsung TV",
        label: "Widget Tizen",
        detail: "ZIP para assinar no Tizen Studio antes de instalar",
        file: "StreamWorks-Tizen-widget.zip",
      },
      {
        platform: "Samsung TV",
        label: "TizenBrew",
        detail: "Pacote do módulo para publicação no npm",
        file: "StreamWorks-TizenBrew.tgz",
      },
    );
  }
  return items.map((d) => ({ ...d, url: `${REPO_URL}/releases/download/v${version}/${d.file}` }));
}
