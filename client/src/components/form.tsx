/** The form and page furniture shared by the account and workspace pages, in the same ledger
 *  style as the intake form so a signed-out page reads as part of the same product. */

export function PageShell({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-1 justify-center px-4 py-6 sm:py-8">
      <main className="w-full max-w-xl">
        <PageHeader eyebrow={eyebrow} title={title} description={description} />
        {children}
      </main>
    </div>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description?: React.ReactNode;
}) {
  return (
    <header className="mb-6 border-b-2 border-ink pb-3">
      <p className="text-xs uppercase tracking-[0.3em] text-brass">{eyebrow}</p>
      <h1 className="mt-1 font-mono text-2xl font-bold tracking-tight sm:text-3xl">{title}</h1>
      {description && <p className="mt-2 max-w-md text-sm text-ink-soft">{description}</p>}
    </header>
  );
}

export function Field({
  label,
  hint,
  ...input
}: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs uppercase tracking-[0.2em] text-brass">{label}</span>
      <input
        {...input}
        className="w-full border-b border-ink bg-transparent py-1 outline-none focus-visible:border-brass"
      />
      {hint && <span className="mt-1 block text-xs text-ink-soft">{hint}</span>}
    </label>
  );
}

export function SubmitButton({
  busy,
  busyLabel,
  children,
  disabled,
}: {
  busy: boolean;
  busyLabel: string;
  children: React.ReactNode;
  disabled?: boolean;
}) {
  return (
    <button
      type="submit"
      disabled={busy || disabled}
      className="w-full border-2 border-ink py-3 text-xs uppercase tracking-[0.3em] transition-colors hover:bg-ink hover:text-paper disabled:opacity-50"
    >
      {busy ? busyLabel : children}
    </button>
  );
}

export function SmallButton({
  className = "",
  ...button
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...button}
      className={`shrink-0 border border-ink px-2 py-1 text-[10px] uppercase tracking-[0.2em] hover:bg-ink hover:text-paper disabled:opacity-50 ${className}`}
    />
  );
}

export function ErrorNote({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-6 border border-fail px-4 py-3 font-mono text-xs text-fail" role="alert">
      {children}
    </p>
  );
}

export function Note({ children }: { children: React.ReactNode }) {
  return (
    <div className="mt-6 border border-rule bg-paper-raised px-4 py-3 font-mono text-xs leading-relaxed">
      {children}
    </div>
  );
}

export function FormLinks({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-6 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-ink-soft [&_a]:underline [&_a:hover]:text-brass">
      {children}
    </p>
  );
}
