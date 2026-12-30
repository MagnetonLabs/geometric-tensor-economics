import Reader from "../../../components/Reader";
import blog from "../../../generated/blog.json";
import { blogUrl, meta } from "../../../lib/site";

export const metadata = meta(
  blog.title,
  "Why copying an existing predictor helped a Bitcoin forecast more than our new signal, and what that tells us about the experiment.",
  blogUrl,
  "blog",
  true,
);

export default function Blog() {
  return <Reader {...blog} />;
}
