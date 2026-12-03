import { describe, expect, it } from "vitest";
import { describe as describeDoc, plainText } from "../src/lib/text.ts";

describe("plainText", () => {
  it("tira marcação, código e HTML", () => {
    const md = "# Título\n\nTexto com [link](a.md), **negrito** e `código`.\n\n```bash\nrm -rf /\n```\n\n<div>html</div>\n\n| a | b |\n| - | - |\n| 1 | 2 |";
    const out = plainText(md);
    expect(out).toContain("Título Texto com link, negrito e código .");
    expect(out).not.toMatch(/rm -rf|<div>|\[|\*\*|---?/);
  });
});

describe("describe", () => {
  it("usa o primeiro parágrafo de prosa", () => {
    expect(describeDoc("# T\n\n![img](a.png)\n\n- lista\n\nO Hub é o launcher.\n\nOutro.")).toBe("O Hub é o launcher.");
  });

  it("corta em ~160 caracteres", () => {
    const out = describeDoc("palavra ".repeat(60));
    expect(out.endsWith("…")).toBe(true);
    expect(out.length).toBeLessThanOrEqual(161);
  });
});
