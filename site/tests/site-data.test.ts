import { existsSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { downloads, releaseUrl } from "../src/lib/downloads.ts";
import { docs } from "../src/lib/navigation.ts";
import { repoRefs } from "../src/lib/repo-assets.ts";

describe("navigation", () => {
  it("todo documento listado existe e tem slug único", () => {
    for (const doc of docs) expect(existsSync(path.join("..", doc.source)), doc.source).toBe(true);
    expect(new Set(docs.map((d) => d.slug)).size).toBe(docs.length);
    for (const doc of docs) expect(doc.slug).toMatch(/^[a-z0-9-]+$/);
  });
});

describe("downloads", () => {
  it("monta os nomes dos arquivos da release da versão", () => {
    const items = downloads("1.20.0");
    expect(items.map((d) => d.file)).toEqual([
      "StreamWorks-Hub-1.20.0-x86_64.AppImage",
      "StreamWorks-Hub-1.20.0-amd64.deb",
      "StreamWorks-Hub-1.20.0-x86_64.rpm",
      "StreamWorks-Hub-1.20.0-x64.pacman",
      "StreamWorks-Android-1.20.0.apk",
      "SHA256SUMS",
    ]);
    expect(items[0].url).toBe(
      "https://github.com/bernardopg/streamworks/releases/download/v1.20.0/StreamWorks-Hub-1.20.0-x86_64.AppImage",
    );
    expect(releaseUrl()).toMatch(/\/releases\/latest$/);
    expect(releaseUrl("1.2.3")).toMatch(/\/releases\/tag\/v1\.2\.3$/);
  });
});

describe("repoRefs", () => {
  it("acha as imagens do repositório citadas no HTML", () => {
    const html = '<img src="/repo/docs/a%20b.png"><a href="/repo/x.svg#f">x</a><img src="/_assets/y.png">';
    expect(repoRefs(html)).toEqual(["docs/a b.png", "x.svg"]);
  });
});
