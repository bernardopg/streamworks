import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { attrUrls, checkDist, main, REQUIRED } from "../scripts/check-dist.ts";

let dist: string;

function put(rel: string, body = ""): void {
  const file = path.join(dist, rel);
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, body);
}

beforeEach(() => {
  dist = mkdtempSync(path.join(tmpdir(), "check-dist-"));
  for (const file of REQUIRED) put(file, file.endsWith(".html") ? "<p>ok</p>" : "");
});

afterEach(() => rmSync(dist, { recursive: true, force: true }));

describe("attrUrls", () => {
  it("separa o srcset e desfaz o &amp;", () => {
    expect(attrUrls("/a.webp 480w, /b.webp 960w")).toEqual(["/a.webp", "/b.webp"]);
    expect(attrUrls("/a.webp 480w")).toEqual(["/a.webp"]);
    expect(attrUrls("/busca?q=1&amp;p=2")).toEqual(["/busca?q=1&p=2"]);
  });
});

describe("checkDist", () => {
  it("aceita links, pastas, âncoras e srcset que existem", () => {
    put("docs/instalar/index.html", '<h2 id="linux">Linux</h2><h2 id="com%20espaço">x</h2>');
    put("img/a.webp");
    put("img/b.webp");
    put(
      "index.html",
      [
        '<a href="/docs/instalar/#linux">',
        '<a href="/docs/instalar#linux">',
        '<a href="/docs/instalar/index.html?x=1">',
        '<img srcset="/img/a.webp 480w, /img/b.webp 960w">',
        '<script src="/app.js"></script>',
        // Externos e protocolo-relativo não são conferidos.
        '<a href="https://github.com/x">',
        '<a href="//cdn.test/y.js">',
        '<a href="#topo">',
      ].join("\n"),
    );
    put("app.js");
    expect(checkDist(dist)).toEqual({ pages: 3, errors: [] });
  });

  it("aponta link, âncora, embutido e arquivo obrigatório que faltam", () => {
    rmSync(path.join(dist, "robots.txt"));
    put("docs/a/index.html", '<h2 id="existe">x</h2>');
    put(
      "index.html",
      [
        '<a href="/nada.html">',
        '<a href="/docs/a/#sumiu">',
        '<img srcset="/img/x.webp 480w, /img/y.webp 960w">',
        "<script>alert(1)</script>",
      ].join("\n"),
    );
    put("404.html", "<style>p{}</style>");
    const { errors } = checkDist(dist);
    expect(errors).toEqual(
      expect.arrayContaining([
        "index.html: /nada.html não existe",
        "index.html: âncora /docs/a/#sumiu não existe",
        "index.html: /img/x.webp não existe",
        "index.html: /img/y.webp não existe",
        "index.html: <script> ou <style> embutido",
        "404.html: <script> ou <style> embutido",
        "falta robots.txt",
      ]),
    );
    expect(errors).toHaveLength(7);
  });

  it("âncora só é conferida em página HTML", () => {
    put("dados.json", "{}");
    put("index.html", '<a href="/dados.json#qualquer">');
    expect(checkDist(dist).errors).toEqual([]);
  });
});

describe("main", () => {
  it("devolve 0 e resume quando está tudo certo", () => {
    const out: string[] = [];
    expect(main([dist], (m) => out.push(m), () => undefined)).toBe(0);
    expect(out).toEqual(["dist/ ok: 2 páginas, links e âncoras internos conferidos"]);
  });

  it("devolve 1 e lista os problemas", () => {
    put("index.html", '<a href="/nada.html">');
    const err: string[] = [];
    expect(main([dist], () => undefined, (m) => err.push(m))).toBe(1);
    expect(err).toEqual(["index.html: /nada.html não existe", "\n1 problema(s) em dist/"]);
  });
});
