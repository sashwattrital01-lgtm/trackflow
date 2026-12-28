import {
  Component,
  useState,
  useEffect,
  useRef,
  type ReactNode,
  type PropsWithChildren,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Moon,
  Sun,
  RefreshCw,
  FileDown,
  ArrowDownToLine,
  X,
  ChevronRight,
} from "lucide-react";
import "@fontsource-variable/manrope";
import "@fontsource-variable/ibm-plex-sans";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./base.css";
import "./app.css";

export const n = (x: number | null | undefined, max = 0) =>
  x == null ? "—" : x.toLocaleString("en-US", { maximumFractionDigits: max });
export const pct = (x: number | null | undefined, places = 1) =>
  x == null ? "—" : (x * 100).toFixed(places) + "%";
export const title = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (a) => a.toUpperCase());
export const query = (
  obj: Record<string, string | number | boolean | undefined>,
) =>
  new URLSearchParams(
    Object.entries(obj)
      .filter(([, v]) => v !== "" && v !== undefined)
      .map(([k, v]) => [k, String(v)]),
  ).toString();
export async function request<T>(
  url: string,
  signal: AbortSignal,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(url, { ...init, signal });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = body?.detail ?? body?.message;
    throw Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((a) => a.msg).join(" · ")
          : "Could not load this result (HTTP " + res.status + ").",
    );
  }
  return res.json();
}
export function useResult<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
) {
  const [state, set] = useState<{ key: string; data?: T; error?: string }>();
  const [retry, refresh] = useState(0);
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    if (key === null) {
      set(undefined);
      return;
    }
    const controller = new AbortController();
    const signal = controller.signal;
    set(undefined);
    const timeout = setTimeout(() => controller.abort("timeout"), 45000);
    latest
      .current(signal)
      .then((data) => {
        if (!signal.aborted) set({ key, data });
      })
      .catch((e) => {
        if (!signal.aborted || signal.reason === "timeout")
          set({
            key,
            error: signal.aborted
              ? "The request timed out."
              : String(e.message ?? e),
          });
      })
      .finally(() => clearTimeout(timeout));
    return () => {
      clearTimeout(timeout);
      controller.abort();
    };
  }, [key, retry]);
  return {
    data: key === state?.key ? state?.data : undefined,
    error: key === state?.key ? state?.error : undefined,
    retry: () => refresh((r) => r + 1),
  };
}
export function useApi<T>(key: string | null) {
  return useResult<T>(key, (signal) => request<T>(key!, signal));
}
export function useDebounce<T>(value: T, delay = 200) {
  const [q, set] = useState(value);
  useEffect(() => {
    let id = setTimeout(() => set(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return q;
}
export function Waiting({
  error,
  retry,
}: {
  error?: string;
  retry: () => void;
}) {
  return error ? (
    <section className="panel empty" role="alert">
      <h2>Result unavailable</h2>
      <p>{error}</p>
      <button onClick={retry}>
        <RefreshCw /> Try again
      </button>
    </section>
  ) : (
    <div role="status" aria-label="Loading results" className="skeleton">
      <div />
      <div />
      <div />
    </div>
  );
}
export function Select({
  label,
  value,
  items,
  onChange,
}: {
  label: string;
  value: string;
  items: (string | [string, string])[];
  onChange: (v: string) => void;
}) {
  return (
    <label className="field">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {items.map((item) => {
          const [v, k] = typeof item === "string" ? [item, item] : item;
          return (
            <option key={v} value={v}>
              {k}
            </option>
          );
        })}
      </select>
    </label>
  );
}
export function Slider({
  label,
  value,
  onChange,
  min,
  max,
  step = 1,
  caption,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min: number;
  max: number;
  step?: number;
  caption?: string;
}) {
  return (
    <label className="field">
      <span className="between">
        {label}
        <b className="mono emph">{caption ?? value}</b>
      </span>
      <input
        type="range"
        aria-label={label}
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(e) => onChange(e.target.valueAsNumber)}
      />
    </label>
  );
}
export function Metric({
  label,
  value,
  hint,
  icon,
}: {
  label: string;
  value: ReactNode;
  hint: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="metric">
      <div className="flex items-center gap-2">
        {icon}
        {label}
      </div>
      <strong>{value}</strong>
      <small>{hint}</small>
    </div>
  );
}
export function Heading({
  over,
  title,
  desc,
  children,
}: PropsWithChildren<{ over: string; title: string; desc?: ReactNode }>) {
  return (
    <div className="heading between">
      <div>
        <div className="eyebrow">{over}</div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      {children}
    </div>
  );
}
export function Modal({
  label,
  children,
  close,
}: PropsWithChildren<{ label: string; close: () => void }>) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={label}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="modal">
        <div className="between">
          <h2>{label}</h2>
          <button className="square" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Shell({
  name,
  logo,
  tabs,
  tab,
  setTab,
  source,
  children,
}: PropsWithChildren<{
  name: string;
  logo: ReactNode;
  tabs: string[];
  tab: string;
  setTab: (t: string) => void;
  source: ReactNode;
}>) {
  const [dark, theme] = useState(
    () =>
      localStorage.getItem(name) === "dark" ||
      (!localStorage.getItem(name) &&
        matchMedia("(prefers-color-scheme: dark)").matches),
  );
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem(name, dark ? "dark" : "light");
  }, [dark]);
  return (
    <>
      <a className="skip" href="#view">
        Skip to content
      </a>
      <header>
        <div className="wrap top">
          <div className="brand">
            <span className="mark">{logo}</span>
            {name}
          </div>
          <nav aria-label="Views">
            {tabs.map((t) => (
              <button
                key={t}
                aria-current={tab === t ? "page" : undefined}
                onClick={() => setTab(t)}
              >
                {t}
              </button>
            ))}
          </nav>
          <button
            aria-label={dark ? "Light mode" : "Dark mode"}
            className="square theme"
            onClick={() => theme(!dark)}
          >
            {dark ? <Sun /> : <Moon />}
          </button>
        </div>
      </header>
      <main id="view" className="wrap">
        {children}
      </main>
      <footer className="wrap between">
        <div>{source}</div>
        <a href="/docs" target="_blank" rel="noreferrer">
          API reference <ChevronRight />
        </a>
      </footer>
    </>
  );
}

export type Cell = string | number | boolean | null;
export function Export({
  name,
  run,
  context,
  headers,
  rows,
}: {
  name: string;
  run: string;
  context: string;
  headers: string[];
  rows: Cell[][];
}) {
  const [busy, setBusy] = useState(false),
    [error, fail] = useState(false);
  const stem =
    name.toLowerCase().replace(/[^a-z0-9]+/g, "-") +
    "-" +
    run.replace(/[^\w-]+/g, "-");
  const csv = () => {
    const escape = (v: Cell) =>
      '"' +
      (typeof v === "string" && /^[\s]*[=+@-]/.test(v) ? "'" : "") +
      String(v ?? "").replaceAll('"', '""') +
      '"';
    const body = [
      ["Run", "Selection", ...headers],
      ...rows.map((row) => [run, context, ...row]),
    ]
      .map((line) => line.map(escape).join(","))
      .join("\r\n");
    const href = URL.createObjectURL(
      new Blob(["\uFEFF", body], { type: "text/csv;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = href;
    a.download = stem + ".csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 3000);
  };
  const pdf = async () => {
    setBusy(true);
    fail(false);
    try {
      const [{ jsPDF }, { autoTable }] = await Promise.all([
        import("jspdf"),
        import("jspdf-autotable"),
      ]);
      const doc = new jsPDF({
        orientation: "landscape",
        unit: "pt",
        format: "a4",
      });
      doc
        .setFont("helvetica", "bold")
        .setFontSize(21)
        .setTextColor("#17253b")
        .text(name, 34, 44);
      doc
        .setFont("helvetica", "normal")
        .setFontSize(10)
        .text("Run " + run, 34, 64);
      const lines = doc.splitTextToSize(context, 766);
      doc.text(lines, 34, 81);
      autoTable(doc, {
        startY: 99 + lines.length * 12,
        margin: 34,
        head: [headers],
        body: rows.map((row) => row.map((v) => String(v ?? "—"))),
        styles: { fontSize: 9, cellPadding: 6 },
        headStyles: { fillColor: "#20334b" },
        alternateRowStyles: { fillColor: "#f1f5f8" },
      });
      doc.save(stem + ".pdf");
    } catch {
      fail(true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="exports">
      <button disabled={!rows.length} onClick={csv} aria-label="Download CSV">
        <ArrowDownToLine />
        CSV
      </button>
      <button
        disabled={busy || !rows.length}
        onClick={pdf}
        aria-label="Download PDF"
      >
        <FileDown />
        {busy ? "Saving…" : "PDF"}
      </button>
      {error && <span role="alert">PDF unavailable. Retry or use CSV.</span>}
    </div>
  );
}
class Boundary extends Component<PropsWithChildren, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main className="wrap empty" role="alert">
        <h1>This view couldn’t load</h1>
        <button onClick={() => location.reload()}>Reload</button>
      </main>
    ) : (
      this.props.children
    );
  }
}
export function mount(element: ReactNode) {
  createRoot(document.getElementById("root")!).render(
    <Boundary>{element}</Boundary>,
  );
}
