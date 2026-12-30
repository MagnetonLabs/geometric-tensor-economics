import type { Metadata } from "next";
export const repo =
  "https://github.com/MagnetonLabs/geometric-tensor-economics";
export const alpha =
  "https://www.alphaxiv.org/abs/2612.geometric-tensor-economics";
export const paperUrl = "/papers/geometric-tensor-economics/";
export const pdf = "/pdf/geometric-tensor-economics.pdf";
export const blogUrl = "/blog/bitcoin-price-discovery/";
export const site = "Geometric Tensor Economics";
export const origin =
  process.env.SITE_URL ||
  (process.env.VERCEL_PROJECT_PRODUCTION_URL
    ? "https://" + process.env.VERCEL_PROJECT_PRODUCTION_URL
    : "https://geometric-tensor-economics.vercel.app");
export function meta(
  title: string,
  description: string,
  path: string,
  art: string,
  article = false,
): Metadata {
  const image = {
    url: new URL("/images/og/" + art + ".png", origin).href,
    width: 1200,
    height: 630,
    alt: title,
  };
  return {
    title,
    description,
    alternates: { canonical: path },
    openGraph: {
      title,
      description,
      siteName: site,
      type: article ? "article" : "website",
      url: path,
      images: [image],
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
      images: [image.url],
    },
  };
}
