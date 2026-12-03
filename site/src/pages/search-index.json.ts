import type { APIRoute } from "astro";
import { getCollection, render } from "astro:content";
import { bySlug, docUrl } from "../lib/navigation.ts";
import { plainText } from "../lib/text.ts";

// Índice estático da busca: lido sob demanda pelo script do site.
export const GET: APIRoute = async () => {
  const entries = await getCollection("docs");
  const index = await Promise.all(
    entries.map(async (entry) => {
      const doc = bySlug.get(entry.id)!;
      const { headings } = await render(entry);
      return {
        title: doc.title,
        section: doc.section,
        url: docUrl(doc.slug),
        headings: headings.filter((h) => h.depth <= 3).map((h) => h.text),
        text: plainText(entry.body ?? "").slice(0, 20000),
      };
    }),
  );
  return new Response(JSON.stringify(index), { headers: { "Content-Type": "application/json" } });
};
