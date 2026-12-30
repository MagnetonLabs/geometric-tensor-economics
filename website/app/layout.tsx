import type { Metadata } from "next";
import localFont from "next/font/local";
import Nav from "../components/Nav";
import Brand from "../components/Brand";
import { alpha, repo, pdf, origin } from "../lib/site";
import "./globals.css";

const face = localFont({
  src: "../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-latin-standard-normal.woff2",
  weight: "200 900",
  variable: "--font-serif",
  display: "swap",
});
const body = localFont({
  src: "../node_modules/@fontsource-variable/manrope/files/manrope-latin-wght-normal.woff2",
  weight: "200 800",
  variable: "--font-sans",
  display: "swap",
});
const mono = localFont({
  src: "../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2",
  weight: "400",
  variable: "--font-mono",
  display: "swap",
  preload: false,
});

export const metadata: Metadata = {
  metadataBase: new URL(origin),
  authors: [{ name: "Matthew Long" }],
  publisher: "YonedaAI Research",
  applicationName: "Geometric Tensor Economics",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={[face.variable, body.variable, mono.variable].join(" ")}
    >
      <body>
        <a href="#main" className="skip">
          Skip to content
        </a>
        <Nav />
        <main id="main">{children}</main>
        <footer className="footer">
          <div className="wrap">
            <Brand />
            <div className="credit">
              Matthew Long <span>/</span> Magneton Labs
            </div>
            <nav aria-label="Resources">
              <a href={alpha}>alphaXiv</a>
              <a href={pdf}>PDF</a>
              <a href={repo}>GitHub</a>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
