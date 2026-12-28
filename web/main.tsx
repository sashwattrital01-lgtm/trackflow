import { useState } from "react";
import {
  AudioLines,
  Disc3,
  Clock3,
  Users,
  RotateCcw,
  Headphones,
  CheckCheck,
} from "lucide-react";
import {
  mount,
  Shell,
  useApi,
  useDebounce,
  n,
  pct,
  query,
  Heading,
  Metric,
  Select,
  Slider,
  Waiting,
  Export,
  title,
} from "./shared";

type Windows = {
  reference_from: string;
  reference_to: string;
  compare_from: string;
  compare_to: string;
};
type Meta = {
  run_id: string;
  filter_options: {
    genre_groups: string[];
    date_min: string;
    date_max: string;
  };
  row_counts: { clean_rows: number };
  default_drift_windows: Windows;
  limitations: string[];
};
type Group = {
  label: string;
  track_count: number;
  duration_p50_sec: number;
  listens_p50: number;
  share_pct: number;
};
type Year = {
  year_created: number;
  track_count: number;
  unique_artists: number;
  duration_p50_sec: number;
  listens_p50: number;
};
type Summary = {
  kpis: {
    track_count: number;
    unique_artists: number;
    unique_albums: number;
    total_duration_hours: number;
    duration_p50_sec: number;
    total_listens: number;
    listens_p50: number;
  };
  top_genres: Group[];
  yearly_growth: Year[];
};
type Track = {
  track_id: number;
  title: string;
  artist_name: string;
  date_created: string;
  genre_group: string;
  listens: number;
  duration_sec: number;
  favorites: number;
};
const clock = (s: number) =>
  Math.floor(Math.round(s) / 60) +
  ":" +
  String(Math.round(s) % 60).padStart(2, "0");
function App() {
  const [tab, set] = useState("Catalog"),
    state = useApi<Meta>("/v1/meta"),
    m = state.data;
  return (
    <Shell
      name="TrackFlow"
      logo={<AudioLines />}
      tabs={["Catalog", "Cohort drift", "Data quality"]}
      tab={tab}
      setTab={set}
      source={
        <>
          Derived from <a href="https://github.com/mdeff/fma">FMA metadata</a> ·
          Defferrard et al. (2017) ·{" "}
          <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> ·{" "}
          {m?.run_id}
        </>
      }
    >
      {!m ? (
        <Waiting {...state} />
      ) : tab === "Catalog" ? (
        <Catalog m={m} />
      ) : tab === "Cohort drift" ? (
        <Drift m={m} />
      ) : (
        <Audit m={m} />
      )}
    </Shell>
  );
}
function Dates({
  label,
  date,
  update,
  m,
}: {
  label: string;
  date: string;
  update: (v: string) => void;
  m: Meta;
}) {
  return (
    <label className="field">
      {label}
      <input
        type="date"
        min={m.filter_options.date_min}
        max={m.filter_options.date_max}
        value={date}
        onChange={(e) => update(e.target.value)}
      />
    </label>
  );
}
function Catalog({ m }: { m: Meta }) {
  const o = m.filter_options,
    [genre, choose] = useState(""),
    [from, start] = useState(o.date_min),
    [to, end] = useState(o.date_max),
    [dur, minimum] = useState(0);
  function reset() {
    choose("");
    start(o.date_min);
    end(o.date_max);
    minimum(0);
  }
  const filters = query({
    genre_group: genre,
    date_from: from,
    date_to: to,
    min_duration_sec: dur || undefined,
  });
  const q = useDebounce(filters, 190);
  const invalid =
    !from || !to || from > to || from < o.date_min || to > o.date_max;
  const state = useApi<Summary>(invalid ? null : "/v1/summary?" + q),
    d = q === filters ? state.data : undefined,
    a = d?.kpis;
  return (
    <>
      <Heading
        over="Free Music Archive   /   09 May 2017"
        title="Catalog overview"
        desc="Explore tracks by date added, genre and length. Listen counts reflect the full historical snapshot."
      >
        {d && a && a.track_count > 0 && (
          <Export
            name="TrackFlow genre breakdown"
            run={m.run_id}
            context={[
              genre || "All genres",
              from + " to " + to,
              "Minimum " + dur + " seconds",
              "FMA metadata, Defferrard et al. (2017), CC BY 4.0",
            ].join(" | ")}
            headers={[
              "Genre",
              "Tracks",
              "Share (%)",
              "Median length (s)",
              "Median listens",
            ]}
            rows={d.top_genres.map((g) => [
              g.label,
              g.track_count,
              g.share_pct,
              g.duration_p50_sec,
              g.listens_p50,
            ])}
          />
        )}
      </Heading>
      <div className="panel filters">
        <Select
          label="Genre group"
          value={genre}
          onChange={choose}
          items={[["", "All genres"], ...o.genre_groups]}
        />
        <Dates label="Added from" date={from} update={start} m={m} />
        <Dates label="Added through" date={to} update={end} m={m} />
        <Slider
          label="Minimum length"
          min={0}
          max={1200}
          step={15}
          value={dur}
          caption={clock(dur)}
          onChange={minimum}
        />
        <button onClick={reset}>
          <RotateCcw /> Reset
        </button>
      </div>
      {invalid ? (
        <div className="callout" role="status">
          Enter a date range between {o.date_min} and {o.date_max}, earliest
          first.
        </div>
      ) : !d || !a ? (
        <Waiting {...state} />
      ) : a.track_count === 0 ? (
        <section className="panel empty">
          <h2>No tracks match</h2>
          <p>Try a longer date range or a shorter minimum length.</p>
          <button onClick={reset}>Clear filters</button>
        </section>
      ) : (
        <>
          <div className="metrics">
            <Metric
              label="Tracks"
              value={n(a.track_count)}
              hint={
                pct(a.track_count / m.row_counts.clean_rows) +
                " of the clean catalog"
              }
              icon={<Disc3 />}
            />
            <Metric
              label="Artists"
              value={n(a.unique_artists)}
              hint={n(a.unique_albums) + " unique albums"}
              icon={<Users />}
            />
            <Metric
              label="Median length"
              value={clock(a.duration_p50_sec)}
              hint={n(a.total_duration_hours, 1) + " hours in total"}
              icon={<Clock3 />}
            />
            <Metric
              label="Listens"
              value={Intl.NumberFormat("en-US", {
                notation: "compact",
                maximumFractionDigits: 1,
              }).format(a.total_listens)}
              hint={n(a.listens_p50, 1) + " median per track"}
              icon={<Headphones />}
            />
          </div>
          <div className="dashboard">
            <Trend years={d.yearly_growth} />
            <section className="panel">
              <div className="between">
                <h2>Genre mix</h2>
                <span className="chip">{d.top_genres.length} groups</span>
              </div>
              <p className="small">Choose a group to filter the catalog.</p>
              <div className="groups">
                {d.top_genres.map((g) => (
                  <button
                    key={g.label}
                    aria-pressed={genre === g.label}
                    aria-label={"Filter " + g.label}
                    onClick={() => choose(genre === g.label ? "" : g.label)}
                    title={n(g.track_count) + " tracks"}
                  >
                    <span>{g.label}</span>
                    <span className="meter">
                      <i
                        style={{
                          width: pct(
                            g.track_count / d.top_genres[0].track_count,
                          ),
                        }}
                      />
                    </span>
                    <span className="mono">{n(g.share_pct, 1)}%</span>
                  </button>
                ))}
              </div>
            </section>
          </div>
          <Details q={q} />
        </>
      )}
    </>
  );
}
function Trend({ years }: { years: Year[] }) {
  const [metric, set] = useState<"track_count" | "unique_artists">(
      "track_count",
    ),
    [hover, focus] = useState<number>();
  const top = Math.max(...years.map((y) => y[metric]), 1);
  const point =
    years.find((y) => y.year_created === hover) ??
    years.find((y) => y[metric] === top) ??
    years[0];
  return (
    <section className="panel stack">
      <div className="between">
        <h2>Catalog additions</h2>
        <div className="seg">
          <button
            aria-pressed={metric === "track_count"}
            onClick={() => set("track_count")}
          >
            Tracks
          </button>
          <button
            aria-pressed={metric === "unique_artists"}
            onClick={() => set("unique_artists")}
          >
            Artists
          </button>
        </div>
      </div>
      {point && (
        <div className="row readout" aria-live="polite">
          <b>{point.year_created}</b>
          <span>{n(point.track_count)} tracks</span>
          <span>{n(point.unique_artists)} artists</span>
          <span>{clock(point.duration_p50_sec)} median</span>
        </div>
      )}
      <div className="plot" onMouseLeave={() => focus(undefined)}>
        {years.map((y) => (
          <button
            key={y.year_created}
            aria-label={
              y.year_created + ", " + n(y[metric]) + " " + title(metric)
            }
            aria-pressed={point === y}
            onFocus={() => focus(y.year_created)}
            onMouseEnter={() => focus(y.year_created)}
            onClick={() => focus(y.year_created)}
          >
            <i style={{ height: pct(y[metric] / top) }} />
            <small>{y.year_created}</small>
          </button>
        ))}
      </div>
      <small>
        Dates record catalog entry. The first and last years may be partial.
      </small>
    </section>
  );
}
function Details({ q }: { q: string }) {
  const [by, sort] = useState("listens");
  const rows = useApi<{ items: Track[] }>(
    "/v1/tracks?limit=10&sort_by=" + by + "&" + q,
  );
  const dist = useApi<{
    overflow_count: number;
    bins: { edge_low: number; edge_high: number; count: number }[];
  }>("/v1/distributions?metric=duration_sec&bins=24&" + q);
  const h = dist.data;
  return (
    <>
      <section className="panel">
        <h2>Track length</h2>
        {!h ? (
          <Waiting {...dist} />
        ) : (
          <>
            <p className="small">
              Track counts by length, up to the 99th percentile.{" "}
              {n(h.overflow_count)} longer tracks fall outside the chart.
            </p>
            <div className="histogram">
              {h.bins.map((b, i) => (
                <div
                  tabIndex={0}
                  key={i}
                  style={{
                    height: pct(
                      b.count / Math.max(1, ...h.bins.map((c) => c.count)),
                    ),
                  }}
                >
                  <span>
                    {clock(b.edge_low)} – {clock(b.edge_high)} · {n(b.count)}{" "}
                    tracks
                  </span>
                </div>
              ))}
            </div>
            {h.bins.length > 0 && (
              <div className="between">
                <small>{clock(h.bins[0].edge_low)}</small>
                <small>{clock(h.bins.at(-1)!.edge_high)}</small>
              </div>
            )}
          </>
        )}
      </section>
      <section className="panel">
        <div className="between">
          <h2>Leading tracks</h2>
          <div className="seg">
            {["listens", "favorites", "duration_sec"].map((k) => (
              <button key={k} aria-pressed={k === by} onClick={() => sort(k)}>
                {k === "duration_sec" ? "Length" : title(k)}
              </button>
            ))}
          </div>
        </div>
        {!rows.data ? (
          <Waiting {...rows} />
        ) : (
          <div className="tablebox">
            <table>
              <thead>
                <tr>
                  {[
                    "Track",
                    "Artist",
                    "Added",
                    "Genre",
                    "Length",
                    "Listens",
                    "Favorites",
                  ].map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.data.items.map((t) => (
                  <tr key={t.track_id}>
                    <td>{t.title}</td>
                    <td>{t.artist_name}</td>
                    <td>{t.date_created}</td>
                    <td>{t.genre_group}</td>
                    <td>{clock(t.duration_sec)}</td>
                    <td>{n(t.listens)}</td>
                    <td>{n(t.favorites)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="small">
          Earlier additions had more time to accumulate listens and favorites.
          These counts do not measure daily popularity.
        </p>
      </section>
    </>
  );
}
type Shift = {
  feature: string;
  psi: number;
  severity: string;
  js_divergence: number;
};
type DriftStats = {
  reference_tracks: number;
  compare_tracks: number;
  numeric_features: Shift[];
  categorical_features: (Shift & {
    categories: {
      category: string;
      reference_share: number;
      compare_share: number;
      delta_pp: number;
    }[];
  })[];
};
function Drift({ m }: { m: Meta }) {
  const [dates, update] = useState(m.default_drift_windows),
    [feature, pick] = useState("genre_group");
  const v = Object.values(dates);
  const ok =
    v.every(
      (d) => d >= m.filter_options.date_min && d <= m.filter_options.date_max,
    ) &&
    dates.reference_from <= dates.reference_to &&
    dates.reference_to < dates.compare_from &&
    dates.compare_from <= dates.compare_to;
  const state = useApi<DriftStats>(ok ? "/v1/drift?" + query(dates) : null),
    d = state.data;
  const cats =
    d?.categorical_features.find((f) => f.feature === feature)?.categories ??
    [];
  const all = d
    ? [...d.numeric_features, ...d.categorical_features].sort(
        (a, b) => b.psi - a.psi,
      )
    : [];
  return (
    <>
      <Heading
        over="Change over time"
        title="Cohort drift"
        desc="Compare the mix of tracks added during two separate periods. All clean records are eligible."
      >
        {d && (
          <Export
            name="TrackFlow cohort drift"
            run={m.run_id}
            context={
              dates.reference_from +
              " to " +
              dates.reference_to +
              " vs " +
              dates.compare_from +
              " to " +
              dates.compare_to +
              " | " +
              title(feature) +
              " | FMA, Defferrard et al. (2017), CC BY 4.0"
            }
            headers={[
              "Category",
              "Earlier share",
              "Later share",
              "Change (pp)",
            ]}
            rows={cats.map((c) => [
              c.category,
              c.reference_share,
              c.compare_share,
              c.delta_pp,
            ])}
          />
        )}
      </Heading>
      <div className="panel filters">
        {(
          [
            "reference_from",
            "reference_to",
            "compare_from",
            "compare_to",
          ] as const
        ).map((k) => (
          <Dates
            key={k}
            label={title(k)}
            m={m}
            date={dates[k]}
            update={(v) => update({ ...dates, [k]: v })}
          />
        ))}
        <button onClick={() => update(m.default_drift_windows)}>
          Reset dates
        </button>
      </div>
      {!ok ? (
        <div role="status" className="callout">
          Choose two non-overlapping periods in chronological order within the
          catalog.
        </div>
      ) : !d ? (
        <Waiting {...state} />
      ) : (
        <>
          <div className="callout">
            <b>{n(d.reference_tracks)}</b> tracks in the reference period and{" "}
            <b>{n(d.compare_tracks)}</b> in the comparison period. A change in
            labeling practices can shift measured genre shares.
          </div>
          <div className="two">
            <section className="panel">
              <div className="between">
                <h2>Share changes</h2>
                <Select
                  label="Group by"
                  value={feature}
                  items={d.categorical_features.map((f) => [
                    f.feature,
                    title(f.feature),
                  ])}
                  onChange={pick}
                />
              </div>
              <div className="tablebox">
                <table>
                  <thead>
                    <tr>
                      <th>Category</th>
                      <th>Earlier</th>
                      <th>Later</th>
                      <th>Δ pp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cats.map((c) => (
                      <tr key={c.category}>
                        <td>{c.category}</td>
                        <td>{pct(c.reference_share)}</td>
                        <td>{pct(c.compare_share)}</td>
                        <td className={c.delta_pp > 0 ? "alt" : "emph"}>
                          {c.delta_pp > 0 ? "+" : ""}
                          {n(c.delta_pp, 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section className="panel">
              <h2>Distribution changes</h2>
              <p>
                Population Stability Index (PSI) measures how much the
                distribution moved. Scores from 0.10 suggest moderate drift and
                0.25 or more indicates high drift. These are review thresholds.
              </p>
              <div className="tablebox">
                <table>
                  <thead>
                    <tr>
                      <th>Feature</th>
                      <th>PSI</th>
                      <th>JS divergence</th>
                      <th>Signal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {all.map((f) => (
                      <tr key={f.feature}>
                        <td>{title(f.feature)}</td>
                        <td>{n(f.psi, 4)}</td>
                        <td>{n(f.js_divergence, 4)}</td>
                        <td
                          className={f.severity === "stable" ? "alt" : "warn"}
                        >
                          {title(f.severity)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}
    </>
  );
}
function Audit({ m }: { m: Meta }) {
  const state = useApi<{
    reconciliation: {
      raw_rows: number;
      clean_rows: number;
      excluded_rows: number;
      reconciles: boolean;
    };
    primary_exclusions: Record<string, number>;
    flags: { flag: string; count: number; description: string }[];
  }>("/v1/quality");
  const d = state.data;
  if (!d) return <Waiting {...state} />;
  const a = d.reconciliation;
  return (
    <>
      <Heading
        over="Source and checks"
        title="Data quality"
        desc="Each excluded row has one primary reason. Diagnostic flags can overlap."
      >
        <span className="chip">
          <CheckCheck />
          {a.reconciles ? "Totals reconcile" : "Review totals"}
        </span>
      </Heading>
      <div className="metrics">
        <Metric
          label="Source rows"
          value={n(a.raw_rows)}
          hint="FMA metadata rc1"
        />
        <Metric
          label="Clean records"
          value={n(a.clean_rows)}
          hint="Included in analysis"
        />
        <Metric
          label="Excluded"
          value={n(a.excluded_rows)}
          hint="Omitted from analysis"
        />
        <Metric
          label="Retention"
          value={pct(a.clean_rows / a.raw_rows, 2)}
          hint="Share of source rows"
        />
      </div>
      <div className="two">
        <section className="panel stack">
          <h2>Primary exclusions</h2>
          {Object.entries(d.primary_exclusions).map(([key, val]) => (
            <div key={key}>
              <div className="between">
                <span>{title(key)}</span>
                <b>{n(val)}</b>
              </div>
              <span className="meter">
                <i style={{ width: pct(val / a.excluded_rows) }} />
              </span>
            </div>
          ))}
        </section>
        <section className="panel">
          <h2>How to read this archive</h2>
          {m.limitations.map((v) => (
            <p key={v}>{v}</p>
          ))}
        </section>
      </div>
      <section className="panel stack">
        <h2>Quality flags</h2>
        {d.flags.map((f) => (
          <div className="between" key={f.flag}>
            <span>{f.description}</span>
            <b>{n(f.count)}</b>
          </div>
        ))}
      </section>
    </>
  );
}
mount(<App />);
