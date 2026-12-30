import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "Gobshite | Speech review", description: "Private local speech corpus control panel" };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en-GB"><body>{children}</body></html>;
}
