import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { repoAssets } from "../src/lib/repo-assets.ts";

const IMAGE = "docs/assets/screenshots/hub-player.png";
const { hooks } = repoAssets();

describe("servidor de desenvolvimento", () => {
  type Handler = (req: { url?: string }, res: { setHeader: unknown; end: unknown }, next: () => void) => void;
  let handler: Handler;

  beforeEach(() => {
    const setup = hooks["astro:server:setup"] as unknown as (options: object) => void;
    setup({ server: { middlewares: { use: (found: Handler) => (handler = found) } } });
  });

  const request = (url?: string) => {
    const [setHeader, end, next] = [vi.fn(), vi.fn(), vi.fn()];
    handler({ url }, { setHeader, end }, next);
    return { setHeader, end, next };
  };

  it("entrega a imagem do repositório com o tipo certo", () => {
    const { setHeader, end, next } = request(`/repo/${IMAGE}?v=1`);
    expect(setHeader).toHaveBeenCalledWith("Content-Type", "image/png");
    expect(end).toHaveBeenCalledWith(readFileSync(path.join("..", IMAGE)));
    expect(next).not.toHaveBeenCalled();
  });

  it.each([undefined, "/docs/hub/", "/repo/README.md", "/repo/sumiu.png"])(
    "passa adiante %s sem ler arquivo",
    (url) => {
      const { end, next } = request(url);
      expect(end).not.toHaveBeenCalled();
      expect(next).toHaveBeenCalledTimes(1);
    },
  );

  it("não entrega imagem de fora do repositório", () => {
    const outside = mkdtempSync(path.join(tmpdir(), "streamworks-site-"));
    try {
      const image = path.join(outside, "fora.png");
      writeFileSync(image, "x");
      const relative = path.relative(path.resolve(".."), image);
      for (const url of [`/repo/${relative}`, `/repo/${encodeURIComponent(relative)}`]) {
        const { end, next } = request(url);
        expect(end, url).not.toHaveBeenCalled();
        expect(next).toHaveBeenCalledTimes(1);
      }
    } finally {
      rmSync(outside, { recursive: true });
    }
  });
});

describe("build", () => {
  let out: string;
  const info = vi.fn();
  const done = () => {
    const hook = hooks["astro:build:done"] as unknown as (options: object) => void;
    hook({ dir: pathToFileURL(`${out}/`), logger: { info } });
  };

  beforeEach(() => {
    out = mkdtempSync(path.join(tmpdir(), "streamworks-site-"));
    mkdirSync(path.join(out, "docs"));
  });
  afterEach(() => rmSync(out, { recursive: true }));

  it("copia uma vez cada imagem citada, em qualquer pasta", () => {
    writeFileSync(path.join(out, "index.html"), `<img src="/repo/${IMAGE}">`);
    writeFileSync(path.join(out, "docs", "a.html"), `<img src="/repo/${IMAGE}">`);
    writeFileSync(path.join(out, "docs", "a.txt"), '<img src="/repo/ignorado.png">');
    done();
    expect(readFileSync(path.join(out, "repo", IMAGE))).toEqual(readFileSync(path.join("..", IMAGE)));
    expect(existsSync(path.join(out, "repo", "ignorado.png"))).toBe(false);
    expect(info).toHaveBeenCalledWith("1 imagens do repositório copiadas para /repo/");
  });

  it.each(["sumiu.png", "../fora.png", "README.md"])("reprova o build que cita %s", (reference) => {
    writeFileSync(path.join(out, "index.html"), `<img src="/repo/${reference}">`);
    expect(done).toThrow(`imagem do repositório inexistente ou fora dele: /repo/${reference}`);
  });
});
