import Link from "next/link";

const NAV = [
  { href: "/", label: "Home" },
  { href: "/catalog/products", label: "Products" },
  { href: "/catalog/categories", label: "Categories" },
  { href: "/catalog/uoms", label: "Units" },
  { href: "/suppliers", label: "Suppliers" },
  { href: "/warehouses", label: "Warehouses" },
];

/** Signed-in application shell. Each page checks the session itself (pages render dynamically). */
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-full flex-1 flex-col">
      <header className="border-b border-zinc-200 dark:border-zinc-800">
        <nav
          aria-label="Main"
          className="mx-auto flex w-full max-w-6xl items-center gap-6 px-6 py-3 text-sm"
        >
          <Link href="/" className="font-semibold">
            SupplyChain AI
          </Link>
          {NAV.slice(1).map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
            >
              {item.label}
            </Link>
          ))}
          <form action="/auth/logout" method="post" className="ml-auto">
            <button className="text-zinc-600 hover:text-zinc-900 dark:text-zinc-400">
              Sign out
            </button>
          </form>
        </nav>
      </header>
      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-6 py-8">
        {children}
      </main>
    </div>
  );
}
