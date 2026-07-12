import type { Metadata } from 'next';
import { Inter, Noto_Sans_Bengali } from 'next/font/google';
import './globals.css';
import { Providers } from './providers';
import Link from 'next/link';

const inter = Inter({ subsets: ['latin'], display: 'swap', variable: '--font-inter' });
const notoBn = Noto_Sans_Bengali({ subsets: ['bengali'], display: 'swap', variable: '--font-noto-bn' });

export const metadata: Metadata = {
  title: 'Multi-Provider Agent Dashboard',
  description: 'bKash SUST CSE Carnival 2026 - Hackathon Prototype',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`h-full ${inter.variable} ${notoBn.variable}`}>
      <body className="min-h-full flex flex-col bg-zinc-50 text-zinc-900">
        <Providers>
          <nav className="flex items-center justify-between px-6 py-3 border-b bg-white shadow-sm">
            <Link href="/" className="text-lg font-bold text-blue-700">Agun Dashboard</Link>
            <div className="flex gap-4 text-sm font-medium">
              <Link href="/admin" className="hover:text-blue-600">Admin</Link>
              <Link href="/simulate" className="hover:text-blue-600">Simulate</Link>
            </div>
          </nav>
          <main className="flex-1">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
