import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import LoadingSpinner from './LoadingSpinner';
import SegmentedToggle from './SegmentedToggle';
import OddsDisclaimer from './OddsDisclaimer';
import useIsMobile from '../hooks/useIsMobile';
import { theme } from '../theme';

/**
 * Ladder Builder -- alt-line Overs combined into parlays at +100 or better
 * (app/nba_ladder.py, app/nfl_ladder.py). Every leg is a real posted Over at
 * the book's own price. NBA legs are heavy favorites with cushion over the
 * line and a strong last 10 (3-5 legs, +100 to +250); NFL legs are picked by
 * our chance vs the price (3-4 legs). Shown as a tab on the NBA and NFL Props
 * pages, and on its own at /nba/ladder.
 */

interface Leg {
  player: string; team: string; game: string; game_id: number; start_utc: string | null;
  market: string; label: string; line: number; threshold: number;
  projection: number; minutes: number | null; blended?: number; main_line?: number;
  price: number; book: string; link: string | null;
  chance: number | null; model_chance?: number; market_chance?: number; book_chance: number;
  edge?: number; ev?: number;
  // NBA
  cushion?: number; cushion_pct?: number; cushion_z?: number; teammate_note?: string | null; l10_hits?: number; l10_games?: number; l10_rate?: number;
}
interface Ladder {
  legs: Leg[]; price: number; decimal: number; chance: number | null; book_chance: number; ev: number | null;
  min_cushion_pct?: number; min_cushion_z?: number; l10_product?: number; same_game?: number;
}
interface Rules {
  min_chance?: number; min_edge?: number; blowout_spread?: number; min_minutes?: number;
  min_price?: number; max_price?: number; min_line?: number; l10_min_rate?: number; l10_games?: number; l10_min_games?: number;
  min_legs?: number; max_legs?: number;
  cushion?: Record<string, { min: number; min_pct: number }>;
  version?: string; rank?: string; starter_rate?: number | null; min_pts_avg?: number | null;
  return_skip?: number | null; return_min_ppg?: number; return_warn?: number; min_lines?: Record<string, number>;
}
interface TopLegsRecord {
  source: 'live' | 'replay'; since: string; through: string; legs: number; hit_pct: number;
  implied_pct: number; by_rank?: Record<string, number>;
}
interface LadderData {
  date?: string | null; week?: number | null; lines_as_of: string | null;
  rules?: Rules; legs: Leg[]; ladders: Ladder[];
  top_legs?: Leg[]; top_legs_record?: TopLegsRecord | null;
}

const shortDate = (d: string) => {
  const [, m, day] = d.split('-').map(Number);
  return `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]} ${day}`;
};

function TopLegs({ legs, record }: { legs: Leg[]; record?: TopLegsRecord | null }) {
  return (
    <>
      <h2 style={{ fontSize: 18, margin: '4px 0 6px' }}>Top 10 legs</h2>
      <div style={{ fontSize: 13, color: theme.textSecondary, marginBottom: 10, lineHeight: 1.5 }}>
        Tonight's best-ranked legs: mix your own ladder from these.
        {record && (
          <>
            {' '}Top-10 legs have hit <strong style={{ color: theme.dataBlue }}>{record.hit_pct}%</strong> ({record.legs} legs,
            {' '}{record.source === 'live' ? 'tracked' : 'replay of this method'} {shortDate(record.since)}–{shortDate(record.through)})
            {' '}vs {record.implied_pct}% their prices implied
            {record.by_rank && Object.keys(record.by_rank).length > 0 && (
              <> · by rank: {Object.entries(record.by_rank).map(([b, v]) => `${b}: ${v}%`).join(', ')}</>
            )}.
          </>
        )}
      </div>
      <div style={{ ...card, border: `1px solid ${theme.dataBlue}` }}>
        {legs.map((l, i) => (
          <div key={`${l.player}-${l.market}-${l.line}`} style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
            <div style={{ minWidth: 22, paddingTop: 8, fontWeight: 700, color: i < 3 ? theme.accent : theme.textMuted }}>{i + 1}</div>
            <div style={{ flex: 1 }}><LegLine l={l} /></div>
            <div style={{ textAlign: 'right', paddingTop: 8, minWidth: 64, fontSize: 13 }}>
              <div style={{ color: theme.dataBlue }}>{l.l10_hits}/{l.l10_games}</div>
              <div style={{ fontSize: 11, color: theme.textMuted }}>last 10</div>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

const pct = (x: number) => `${Math.round(x * 100)}%`;
const odds = (p: number) => (p > 0 ? `+${p}` : `${p}`);
const card: React.CSSProperties = {
  background: theme.bgCard, border: `1px solid ${theme.border}`, borderRadius: 10, padding: 14, marginBottom: 12,
};

const isCushionLeg = (l: Leg) => l.cushion_pct != null;
const cushionText = (l: Leg) => (l.cushion_z != null
  ? `+${l.cushion?.toFixed(1)} / ${l.cushion_z.toFixed(2)} SD`
  : `+${l.cushion?.toFixed(1)} / ${pct(l.cushion_pct ?? 0)}`);
// cushion in rough standard deviations (cushion / sqrt(line)) -- how the current NBA method ranks
const sdText = (z: number) => `${z.toFixed(2)} SD`;

function LegLine({ l }: { l: Leg }) {
  const body = (
    <>
      <strong>{l.player}</strong> <span style={{ color: theme.textSecondary }}>({l.team})</span>{' '}
      {l.threshold}+ {l.label} <strong>{odds(l.price)}</strong> <span style={{ color: theme.textSecondary }}>{l.book}</span>
    </>
  );
  return (
    <div style={{ padding: '6px 0', borderTop: `1px solid ${theme.border}`, fontSize: 14 }}>
      {l.link ? <a href={l.link} target="_blank" rel="noreferrer" style={{ color: theme.textPrimary, textDecoration: 'none' }}>{body}</a> : body}
      <div style={{ fontSize: 12, color: theme.textMuted, marginTop: 2 }}>
        {isCushionLeg(l) ? (
          <>
            Line {l.line} · projects {l.projection} (cushion {cushionText(l)}) · L10 {l.l10_hits}/{l.l10_games}
            {l.minutes ? ` · ${l.minutes} min` : ''} · {l.game}
            {l.teammate_note && (
              <div style={{ color: theme.warningText, marginTop: 2 }}>⚠ {l.teammate_note} — his recent numbers came in a different role</div>
            )}
          </>
        ) : (
          <>
            Projects {l.projection}{l.minutes ? ` at ${l.minutes} min` : ''}{l.main_line != null ? ` (main line ${l.main_line})` : ''}
            {l.chance != null ? ` · our chance ${pct(l.chance)} vs ${pct(l.book_chance)} priced` : ''} · {l.game}
          </>
        )}
      </div>
    </div>
  );
}

type Book = 'fanduel' | 'draftkings' | 'betmgm';

interface Props {
  sport: 'nba' | 'nfl';
  fetcher: (book: Book) => Promise<{ data: LadderData }>;
  /** false when shown as a tab inside another page that has its own heading */
  standalone?: boolean;
}

export default function LadderBuilder({ sport, fetcher, standalone = true }: Props) {
  const isMobile = useIsMobile();
  const [book, setBook] = useState<Book>(() => {
    try {
      const saved = localStorage.getItem(`${sport}-ladder-book`);
      return saved === 'draftkings' || saved === 'betmgm' ? saved : 'fanduel';
    } catch { return 'fanduel'; }
  });
  const [market, setMarket] = useState('all');
  const [data, setData] = useState<LadderData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true); setError(null);
    fetcher(book)
      .then((r) => setData(r.data))
      .catch(() => setError('Could not load the ladder builder.'))
      .finally(() => setLoading(false));
  }, [book, fetcher]);

  const markets = useMemo(() => Array.from(new Set((data?.legs ?? []).map((l) => l.label))).sort(), [data]);
  const legs = (data?.legs ?? []).filter((l) => market === 'all' || l.label === market);

  return (
    <div style={standalone ? { maxWidth: 1000, margin: '0 auto', padding: isMobile ? '16px 16px 40px' : '24px 24px 48px' } : {}}>
      {standalone && <h1 style={{ fontSize: isMobile ? 22 : 26, margin: '0 0 6px' }}>{sport.toUpperCase()} Ladder Builder</h1>}
      <p style={{ color: theme.textSecondary, fontSize: 14, margin: '0 0 12px', lineHeight: 1.5 }}>
        {sport === 'nba' ? (
          <>
            Heavy-favorite alt-line Overs where our <Link to="/nba/projections" style={{ color: theme.dataBlue }}>projection</Link> sits
            well above the line and the player has been clearing it lately, built into 3–5 leg ladders paying +100 to +250.
            Legs come from at least two teams and can share a game.
          </>
        ) : (
          <>
            Alt-line Overs that our <Link to="/nfl/projections" style={{ color: theme.dataBlue }}>projections</Link> like
            more than the price does, built into 3–4 leg ladders paying +100 or better. Legs come from at least two teams
            and can share a game. Chances use the projection blended toward the betting line, as on the projections
            page. Books post most alternate ladders late in the week.
          </>
        )}
      </p>
      <OddsDisclaimer fetchedAt={data?.lines_as_of ?? null} compact={isMobile} />

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '8px 0 16px' }}>
        <SegmentedToggle
          value={book}
          onChange={(v: Book) => { setBook(v); try { localStorage.setItem(`${sport}-ladder-book`, v); } catch { /* private mode */ } }}
          options={[{ value: 'fanduel', label: 'FanDuel' }, { value: 'draftkings', label: 'DraftKings' }, { value: 'betmgm', label: 'BetMGM' }]}
          fullWidth={isMobile}
        />
      </div>

      {loading ? <LoadingSpinner /> : error ? (
        <div style={{ color: theme.warningText }}>{error}</div>
      ) : !data?.legs.length ? (
        <div style={{ color: theme.textSecondary }}>
          No qualifying alt lines right now — {sport === 'nfl' ? 'most alternate ladders go up late in the week, or ' : ''}projections or lines may not be posted yet.
        </div>
      ) : (
        <>
          <h2 style={{ fontSize: 18, margin: '4px 0 10px' }}>{sport === 'nba' ? "Tonight's ladders" : `Week ${data.week ?? ''} ladders`}</h2>
          {!data.ladders.length && (
            <div style={{ color: theme.textSecondary, marginBottom: 16 }}>
              No {sport === 'nba' ? '3–5 leg combination lands between +100 and +250' : '3–4 leg combination reaches +100'} right now.
            </div>
          )}
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(300px, 1fr))', gap: 12 }}>
            {data.ladders.map((lad, i) => (
              <div key={i} style={i === 0 ? { ...card, border: `2px solid ${theme.accent}` } : card}>
                {i === 0 && (
                  <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: 1, color: theme.accent, marginBottom: 6 }}>
                    ★ TODAY'S TOP LADDER
                  </div>
                )}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                  <strong style={{ fontSize: 20, color: theme.dataBlue }}>{odds(lad.price)}</strong>
                  <span style={{ fontSize: 13, color: theme.textSecondary }}>
                    {lad.min_cushion_z != null && data.rules?.rank === 'cushion_z'
                      ? `${lad.legs.length} legs · weakest cushion ${sdText(lad.min_cushion_z)}`
                      : lad.min_cushion_pct != null
                      ? `${lad.legs.length} legs · weakest cushion ${pct(lad.min_cushion_pct)}`
                      : `hits ${pct(lad.chance ?? 0)} by our numbers · price implies ${pct(lad.book_chance)}`}
                  </span>
                </div>
                {lad.legs.map((l) => <LegLine key={`${l.player}-${l.market}-${l.line}`} l={l} />)}
                {(lad.same_game ?? 0) > 0 && (
                  <div style={{ fontSize: 12, color: theme.textMuted, marginTop: 8 }}>
                    {lad.same_game} legs share a game: the book prices those as a same-game parlay, so the payout may be lower than {odds(lad.price)}.
                  </div>
                )}
              </div>
            ))}
          </div>
          <div style={{ fontSize: 12, color: theme.textMuted, margin: '2px 0 22px', lineHeight: 1.5 }}>
            Combined prices multiply the legs. When two or more legs share a game, the book prices them as a same-game parlay, which usually pays less: check the slip.
            Prices move — check the slip before placing. Projections, not guarantees.
          </div>

          {sport === 'nba' && (data.top_legs?.length ?? 0) > 0 && (
            <TopLegs legs={data.top_legs ?? []} record={data.top_legs_record} />
          )}

          <h2 style={{ fontSize: 18, margin: '4px 0 6px' }}>Best alt lines</h2>
          <div style={{ fontSize: 13, color: theme.textSecondary, marginBottom: 10, lineHeight: 1.5 }}>
            {sport === 'nba' && data.rules?.cushion ? (
              <>
                Every qualifying rung (points, rebounds, assists and PRA only, {data.rules.min_lines
                  ? Object.entries(data.rules.min_lines).map(([m, v]) => `${m === 'PRA' ? 'PRA' : m.toLowerCase()} ${Math.ceil(v)}+`).join(', ')
                  : `${Math.ceil(data.rules.min_line ?? 3.5)}+ or higher`}): priced {data.rules.min_price} to {data.rules.max_price};
                {data.rules.starter_rate ? ` a starter in ${pct(data.rules.starter_rate)}+ of his last ${data.rules.l10_games ?? 10} games;` : ''}
                {data.rules.min_pts_avg ? ` averaging ${data.rules.min_pts_avg}+ points over his last ${data.rules.l10_games ?? 10};` : ''}
                {data.rules.return_skip != null
                  ? ` no ${data.rules.return_min_ppg ?? 15}+ ppg teammate back tonight after playing in ${data.rules.return_skip === 1 ? '0–1' : `0–${data.rules.return_skip}`} of his last ${data.rules.l10_games ?? 10} (${data.rules.return_skip + 1}–${data.rules.return_warn ?? 3} shows a ⚠ warning);`
                  : ''} our projection above the line by
                at least {Object.entries(data.rules.cushion).map(([m, c]) => `${c.min} and ${pct(c.min_pct)} (${m === 'PRA' ? 'PRA' : m.toLowerCase()})`).join(', ')};
                cleared that line in {pct(data.rules.l10_min_rate ?? 0.8)}+ of his last {data.rules.l10_games ?? 10} games
                ({data.rules.l10_min_games ?? 6}+ played this season); {data.rules.min_minutes ?? 20}+ projected minutes; and not on
                a {data.rules.blowout_spread ?? 10}+ point favorite (blowout risk).
                {data.rules.rank === 'cushion_z'
                  ? ' Sorted by cushion in standard deviations (cushion ÷ √line), so 4 points of room on a 20-point line counts for less than on an 8-point line; ladders rank by their weakest leg.'
                  : ' Sorted by cushion %.'}
              </>
            ) : (
              <>
                Every qualifying rung: our chance {data.rules?.min_chance != null ? `${pct(data.rules.min_chance)}+` : ''}, at least
                {data.rules?.min_edge != null ? ` ${pct(data.rules.min_edge)}` : ' a few points'} above what the price implies, and
                rushing markets for running backs only.
              </>
            )}
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
            {['all', ...markets].map((m) => (
              <button key={m} onClick={() => setMarket(m)}
                style={{ padding: '4px 10px', borderRadius: 14, fontSize: 12, cursor: 'pointer',
                         border: `1px solid ${market === m ? theme.dataBlue : theme.border}`,
                         background: market === m ? theme.bgCardHover : 'transparent', color: theme.textPrimary }}>
                {m === 'all' ? 'All' : m}
              </button>
            ))}
          </div>
          <div style={card}>
            {legs.map((l) => (
              <div key={`${l.player}-${l.market}-${l.line}`} style={{ display: 'flex', justifyContent: 'space-between', gap: 10 }}>
                <div style={{ flex: 1 }}><LegLine l={l} /></div>
                <div style={{ textAlign: 'right', paddingTop: 8, minWidth: 64, fontSize: 13 }}>
                  {isCushionLeg(l) ? (
                    <>
                      <div style={{ color: theme.dataBlue }}>
                        {l.cushion_z != null && data.rules?.rank === 'cushion_z' ? `+${sdText(l.cushion_z)}` : `+${pct(l.cushion_pct ?? 0)}`}
                      </div>
                      <div style={{ fontSize: 11, color: theme.textMuted }}>cushion</div>
                    </>
                  ) : (
                    <>
                      <div style={{ color: theme.dataBlue }}>{(l.ev ?? 0) > 0 ? '+' : ''}{Math.round((l.ev ?? 0) * 100)}%</div>
                      <div style={{ fontSize: 11, color: theme.textMuted }}>exp. return</div>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
