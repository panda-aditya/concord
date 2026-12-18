import type { Metadata } from "next";
import { Geist_Mono, Instrument_Sans } from "next/font/google";
import Link from "next/link";
import { ThemeToggle } from "@/components/theme-toggle";
import "./globals.css";

const instrument = Instrument_Sans({ variable: "--font-instrument", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Concord",
  description: "Payment reconciliation for Razorpay merchants",
};

// Runs before first paint: the saved choice, else the system setting. Dark when neither is known.
const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("concord.theme");if(t!=="light"&&t!=="dark")t=matchMedia("(prefers-color-scheme: light)").matches?"light":"dark";document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;

function Mark() {
  // A 3×3 grid of records with one left over: the one a person has to look at.
  const cells = Array.from({ length: 9 }, (_, i) => i);
  return (
    <span className="grid size-5 grid-cols-3 gap-[2px]" aria-hidden>
      {cells.map((i) => (
        <span key={i} className={`rounded-[1px] ${i === 5 ? "bg-accent" : "bg-ink"}`} />
      ))}
    </span>
  );
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" suppressHydrationWarning
      className={`${instrument.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="flex min-h-full flex-col font-sans">
        <header className="sticky top-0 z-30 border-b border-line bg-page/75 backdrop-blur-md">
          <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3 sm:px-8">
            <Link href="/" className="flex items-center gap-3">
              <Mark />
              <span className="text-[1.05rem] font-semibold tracking-tight text-ink">Concord</span>
              <span className="eyebrow hidden text-faint sm:inline">Reconciliation</span>
            </Link>
            <div className="flex items-center gap-2">
              <span className="eyebrow hidden items-center gap-2 text-muted md:flex">
                <span className="size-1.5 rounded-full bg-good" aria-hidden />
                Read-only · no money moves
              </span>
              <Link href="/" className="pill border-transparent px-3 text-muted hover:text-ink">Runs</Link>
              <ThemeToggle />
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-5 py-8 sm:px-8 sm:py-10">{children}</main>
        <footer className="border-t border-line">
          <div className="eyebrow mx-auto flex max-w-7xl flex-wrap justify-between gap-2 px-5 py-5 text-faint sm:px-8">
            <span>Concord · amounts exact to the paisa</span>
            <span>Reviews write a hash-chained audit event</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
