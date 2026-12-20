import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "IDAP | Intelligent Data Analytics",
  description: "Profile, clean, and analyze tabular datasets with traceable execution.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
