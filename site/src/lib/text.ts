// Texto simples a partir do Markdown dos documentos: para a busca e para a
// meta description. Não precisa ser perfeito, só legível e sem marcação.

const STRIP: [RegExp, string][] = [
  [/```[\s\S]*?```/g, " "], // blocos de código
  [/<!--[\s\S]*?-->/g, " "],
  [/<[^>]+>/g, " "], // HTML embutido
  [/!\[[^\]]*\]\([^)]*\)/g, " "], // imagens
  [/\[([^\]]*)\]\([^)]*\)/g, "$1"], // links
  [/^\s{0,3}#{1,6}\s+/gm, ""], // marcadores de título
  [/^\s*>\s?/gm, ""], // citações
  [/^\s*\|?[\s:|-]+\|[\s:|-]*$/gm, " "], // separador de tabela
  [/[|*_`~]/g, " "],
];

export function plainText(markdown: string): string {
  let out = markdown;
  for (const [pattern, replacement] of STRIP) out = out.replace(pattern, replacement);
  return out.replace(/\s+/g, " ").trim();
}

/** Primeiro parágrafo de prosa, cortado em ~160 caracteres. */
export function describe(markdown: string, limit = 160): string {
  const paragraphs = markdown
    .replace(/```[\s\S]*?```/g, "")
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter((p) => p && !/^(#|<|!\[|\||- |\* |\d+\. |>|\[!)/.test(p));
  const text = plainText(paragraphs[0] ?? "");
  if (text.length <= limit) return text;
  return `${text.slice(0, limit).replace(/\s+\S*$/, "")}…`;
}
