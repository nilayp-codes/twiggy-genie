import { AppHeader } from "@/components/AppHeader";

export function FormShell({ title, intro, children }: { title: string; intro: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="min-h-dvh">
      <AppHeader />
      <main id="main" className="mx-auto w-full max-w-lg px-4 py-4 sm:py-8">
        <h1 className="text-2xl font-bold text-leaf-deep sm:text-3xl">{title}</h1>
        <p className="mt-1 mb-3 text-muted sm:mb-5">{intro}</p>
        {children}
      </main>
    </div>
  );
}

export function SubmitRow({ busy, slow, error, label }: { busy: boolean; slow: boolean; error: string; label: string }) {
  return (
    <div>
      {error && <p role="alert" className="error-text mb-2">{error}</p>}
      <button type="submit" className="btn-primary w-full" disabled={busy}>{busy ? "One moment…" : label}</button>
      <p role="status" className="mt-2 text-center text-sm text-muted empty:hidden">
        {slow ? "Waking up the kitchen…" : ""}
      </p>
    </div>
  );
}
