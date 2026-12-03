import { defineCollection } from "astro:content";
import { glob } from "astro/loaders";
import { bySource, docs } from "./lib/navigation.ts";

// Os documentos são lidos da raiz do repositório; o id é o slug do site.
const docsCollection = defineCollection({
  loader: glob({
    pattern: docs.map((d) => d.source),
    base: "..",
    generateId: ({ entry }) => {
      const doc = bySource.get(entry);
      if (!doc) throw new Error(`documento fora de navigation.ts: ${entry}`);
      return doc.slug;
    },
  }),
});

export const collections = { docs: docsCollection };
