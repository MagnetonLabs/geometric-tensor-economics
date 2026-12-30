import { origin, paperUrl, blogUrl } from "../lib/site";
export const dynamic = "force-static";
export default function sitemap() {
  return [
    "/",
    paperUrl,
    blogUrl,
    "/experiments/",
    "/information/",
    "/proofs/",
    "/engine/",
    "/sources/",
  ].map((path) => ({ url: origin + path }));
}
