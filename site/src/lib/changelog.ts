// Lê o CHANGELOG.md (Keep a Changelog) para a página inicial: versão atual,
// data e destaques das últimas releases.

export interface Release {
  version: string;
  date: string;
  highlights: string[];
}

const RELEASE = /^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})\s*$/gm;
const MD_LINK = /!?\[([^\]]*)\]\([^)]*\)/g;
const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

/**
 * Primeira frase do item, sem links e com crases pareadas. Dois-pontos não
 * encerram a frase: no changelog eles separam a área ("Hub, Configurações:")
 * da mudança, e só a área não diz nada.
 */
export function firstSentence(text: string, limit = 150): string {
  let out = text.replace(/\s+/g, " ").replace(MD_LINK, "$1").replaceAll("**", "").trim();
  const stop = /[.;]\s/.exec(out);
  if (stop && stop.index <= limit) out = out.slice(0, stop.index);
  else if (out.length > limit) out = `${out.slice(0, limit).replace(/\s+\S*$/, "")}…`;
  out = out.replace(/[.;]$/, "");
  if ((out.match(/`/g) ?? []).length % 2) out = out.replaceAll("`", "");
  return out;
}

function items(body: string): string[] {
  const found: string[] = [];
  let current: string[] = [];
  const flush = () => {
    if (current.length) found.push(current.join(" "));
    current = [];
  };
  for (const line of body.split("\n")) {
    if (line.startsWith("- ")) {
      flush();
      current = [line.slice(2)];
    } else if (current.length && /^\s{2,}\S/.test(line) && !/^\s*- /.test(line)) {
      current.push(line.trim());
    } else {
      flush();
    }
  }
  flush();
  return found;
}

export function parseReleases(changelog: string, count = 3, bullets = 4): Release[] {
  const matches = [...changelog.matchAll(RELEASE)];
  if (!matches.length) throw new Error("CHANGELOG.md sem release '## [x.y.z] - AAAA-MM-DD'");
  return matches.slice(0, count).map((m, i) => {
    const end = matches[i + 1]?.index ?? changelog.length;
    const body = changelog.slice((m.index ?? 0) + m[0].length, end);
    return { version: m[1], date: m[2], highlights: items(body).slice(0, bullets).map((t) => firstSentence(t)) };
  });
}

export function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** Âncora que o Astro (github-slugger) gera para o título da release. */
export function releaseAnchor(release: Release): string {
  return `${release.version.replaceAll(".", "")}---${release.date}`;
}
