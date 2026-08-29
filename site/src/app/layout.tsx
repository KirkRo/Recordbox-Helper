import type { Metadata } from "next";
import { JetBrains_Mono, Manrope } from "next/font/google";

import { Analytics } from "@/components/analytics";
import { AuthError } from "@/components/auth-error";

import "./globals.css";

// В DESIGN.md указан Hanken Grotesk, но кириллицы у него нет, а сайт целиком
// русский. Manrope того же геометрического склада и с полной кириллицей.
const manrope = Manrope({
  subsets: ["latin", "cyrillic"],
  variable: "--font-manrope",
  display: "swap",
});

const jetbrains = JetBrains_Mono({
  subsets: ["latin", "cyrillic"],
  variable: "--font-jetbrains",
  display: "swap",
});

export const metadata: Metadata = {
  title: "rbmate — помощник диджея",
  description:
    "Отвечает не на вопрос «что поставить», а на вопрос «когда и как свести». "
    + "Слушает, что играет, и показывает, сколько осталось до перехода.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={`${manrope.variable} ${jetbrains.variable}`}>
      <body className="min-h-screen antialiased">
        <Analytics />
        <AuthError />
        {children}
      </body>
    </html>
  );
}
