import { z } from "zod";
import { ApiError, request } from "@/lib/api";

// The knowledge base the coach searches. Searching it is free: no model is called.

const hitSchema = z.object({
  chunk_id: z.string(),
  title: z.string(),
  section: z.string(),
  url: z.string(),
  snippet: z.string(),
  score: z.number(),
  bm25_rank: z.number().int().nullable().optional(),
  vector_rank: z.number().int().nullable().optional(),
});
const searchSchema = z.object({ hits: z.array(hitSchema) });

export type DocHit = z.infer<typeof hitSchema>;

export async function searchDocs(q: string, k = 5): Promise<DocHit[]> {
  const params = new URLSearchParams({ q, k: String(k) });
  const data = await request<unknown>(`/docs/search?${params}`);
  const parsed = searchSchema.safeParse(data);
  if (!parsed.success) throw new ApiError("The server sent an unexpected reply. Reload the page and try again.", 0);
  return parsed.data.hits;
}
