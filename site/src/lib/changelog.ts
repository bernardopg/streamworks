// Lê o CHANGELOG.md (Keep a Changelog) para a página inicial: versão atual,
// data e destaques das últimas releases.

export interface Release {
  version: string;
  date: string;
  highlights: string[];
}

const RELEASE = /^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})\s*$/gm;
const MD_LINK = /!?\[([^\]]*)\]\([^)]*\)/g;
/** Ids de tarefa entre parênteses, como "(ADD-08)": servem ao changelog, não a quem usa. */
const TASK_REF = /\s*\((?:[A-Z]{2,5}-\d+(?:,\s*)?)+\)/g;
const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

/**
 * Primeira frase do item, sem links e com crases pareadas, ou `null` quando
 * ela passa de `limit`: a página inicial mostra frases inteiras, nunca um
 * corte com reticências. Dois-pontos não encerram a frase: no changelog eles
 * separam a área ("Hub, Configurações:") da mudança, e só a área não diz nada.
 */
export function firstSentence(text: string, limit = 170): string | null {
  let out = text.replace(/\s+/g, " ").replace(MD_LINK, "$1").replace(TASK_REF, "").replaceAll("**", "").trim();
  const stop = /[.;]\s/.exec(out);
  if (stop) out = out.slice(0, stop.index);
  out = out.replace(/[.;]$/, "");
  if (out.length > limit) return null;
  if ((out.match(/`/g) ?? []).length % 2) out = out.replaceAll("`", "");
  return out;
}

/**
 * Itens que só interessam a quem desenvolve o projeto: bancada, CI,
 * dependências, rotas da API e caminhos do repositório. A página inicial
 * fala com quem usa; o changelog completo continua com tudo.
 */
const INTERNAL_AREA = /^(bancada|dependências|ci|testes|cobertura|documentação|tarefas|agentes|site|release|empacotamento)\b/i;
const INTERNAL_TEXT = /`[^`]*(?:\/|\.py|\.sh|\.ts|\.kt)[^`]*`|\bPR\b|\bworkflow\b/;

export function isUserFacing(sentence: string): boolean {
  return !sentence.startsWith("`") && !INTERNAL_AREA.test(sentence) && !INTERNAL_TEXT.test(sentence);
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
    const highlights = items(body)
      .map((t) => firstSentence(t))
      .filter((t): t is string => t !== null && isUserFacing(t))
      .slice(0, bullets);
    return { version: m[1], date: m[2], highlights };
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
