import { describe, expect, it } from "vitest";
import { type Kind, rewriteLink } from "../src/lib/links.ts";

const files: Record<string, Kind> = {
  "docs/platforms/hub.md": "blob",
  "docs/assets/screenshots/a.png": "blob",
  "src/control_room_server.py": "blob",
  "deploy/docker": "tree",
};
const kindOf = (p: string): Kind => files[p] ?? null;

describe("rewriteLink", () => {
  it("documento publicado vira página do site, com âncora", () => {
    expect(rewriteLink("../platforms/hub.md#player", "docs/architecture/overview.md", kindOf).url).toBe(
      "/docs/hub/#player",
    );
  });

  it("imagem do repositório é servida em /repo/", () => {
    expect(rewriteLink("docs/assets/screenshots/a.png", "README.md", kindOf).url).toBe(
      "/repo/docs/assets/screenshots/a.png",
    );
  });

  it("arquivo e pasta não publicados apontam para o GitHub", () => {
    expect(rewriteLink("../../src/control_room_server.py", "docs/operations/x.md", kindOf).url).toBe(
      "https://github.com/bernardopg/streamworks/blob/main/src/control_room_server.py",
    );
    expect(rewriteLink("/deploy/docker", "README.md", kindOf).url).toBe(
      "https://github.com/bernardopg/streamworks/tree/main/deploy/docker",
    );
  });

  it("links externos, âncoras e caminhos inexistentes ficam como estão", () => {
    for (const url of ["https://example.com/a.md", "mailto:x@example.com", "#secao", "nao-existe.md", "../../../fora.md"]) {
      expect(rewriteLink(url, "docs/a/b.md", kindOf).url).toBe(url);
    }
  });
});
