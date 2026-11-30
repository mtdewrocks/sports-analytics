import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import LoadingSpinner from './LoadingSpinner';
import SegmentedToggle from './SegmentedToggle';
import OddsDisclaimer from './OddsDisclaimer';
import useIsMobile from '../hooks/useIsMobile';
import { theme } from '../theme';

/**
 * Ladder Builder -- alt-line Overs our projections like, combined into 3-4
 * leg parlays at +100 or better (app/nba_ladder.py, app/nfl_ladder.py). Every
 * leg is a real posted Over at the book's own price. Shown as a tab on the
 * NBA and NFL Props pages, and on its own at /nba/ladder.
 */

interface Leg {
  player: string; team: string; game: string; game_id: number; start_utc: string | null;
  market: string; label: string; line: number; threshold: number;
  projection: number; minutes: number | null; blended?: number; main_line?: number;
  price: number; book: string; link: string | null;
  chance: number; model_chance: number; market_chance: number; book_chance: number;
  edge: number; ev: number;
}
interface Ladder { legs: Leg[]; price: number; decimal: number; chance: number; book_chance: number; ev: number }
interface LadderData {
  date?: string | null; week?: number | null; lines_as_of: string | null;
  rules?: { min_chance: number; min_edge: number; blowout_spread: number; min_minutes: number };
  legs: Leg[]; ladders: Ladder[];
}

const pct = (x: number) => `${Math.round(x * 100)}%`;
const odds = (p: number) => (p > 0 ? `+${p}` : `${p}`);
const card: React.CSSProperties = {
  background: theme.bgCard, border: `1px solid ${theme.border}`, borderRadius: 10, padding: 14, marginBottom: 12,
};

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
        Projects {l.projection}{l.minutes ? ` at ${l.minutes} min` : ''}{l.main_line != null ? ` (main line ${l.main_line})` : ''} · our chance {pct(l.chance)} vs {pct(l.book_chance)} priced · {l.game}
      </div>
    </div>
  );
}

interface Props {
  sport: 'nba' | 'nfl';
  fetcher: (onlyFanDuel: boolean) => Promise<{ data: LadderData }>;
  /** false when shown as a tab inside another page that has its own heading */
  standalone?: boolean;
}

export default function LadderBuilder({ sport, fetcher, standalone = true }: Props) {
  const isMobile = useIsMobile();
  const [fdOnly, setFdOnly] = useState<'any' | 'fd'>(() => {
    try { return (localStorage.getItem(`${sport}-ladder-book`) as 'any' | 'fd') || 'any'; } catch { return 'any'; }
  });
  const [market, setMarket] = useState('all');
  const [data, setData] = useState<LadderData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true); setError(null);
    fetcher(fdOnly === 'fd')
      .then((r) => setData(r.data))
      .catch(() => setError('Could not load the ladder builder.'))
      .finally(() => setLoading(false));
  }, [fdOnly, fetcher]);

  const markets = useMemo(() => Array.from(new Set((data?.legs ?? []).map((l) => l.label))).sort(), [data]);
  const legs = (data?.legs ?? []).filter((l) => market === 'all' || l.label === market);

  return (
    <div style={standalone ? { maxWidth: 1000, margin: '0 auto', padding: isMobile ? '16px 16px 40px' : '24px 24px 48px' } : {}}>
      {standalone && <h1 style={{ fontSize: isMobile ? 22 : 26, margin: '0 0 6px' }}>{sport.toUpperCase()} Ladder Builder</h1>}
      <p style={{ color: theme.textSecondary, fontSize: 14, margin: '0 0 12px', lineHeight: 1.5 }}>
        Alt-line Overs that our <Link to={`/${sport}/projections`} style={{ color: theme.dataBlue }}>projections</Link> like
        more than the price does, built into 3–4 leg ladders paying +100 or better. Legs come from different games
        and at least two teams. {sport === 'nba'
          ? "Chances blend our projection with the books' own view of each rung, at tonight's default minutes."
          : 'Chances use the projection blended toward the betting line, as on the projections page. Books post most alternate ladders late in the week.'}
      </p>
      <OddsDisclaimer fetchedAt={data?.lines_as_of ?? null} compact={isMobile} />

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '8px 0 16px' }}>
        <SegmentedToggle
          value={fdOnly}
          onChange={(v: 'any' | 'fd') => { setFdOnly(v); try { localStorage.setItem(`${sport}-ladder-book`, v); } catch { /* private mode */ } }}
          options={[{ value: 'any', label: 'Best price, any book' }, { value: 'fd', label: 'FanDuel only' }]}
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
              No 3–4 leg combination reaches +100 from separate games right now.
            </div>
          )}
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(300px, 1fr))', gap: 12 }}>
            {data.ladders.map((lad, i) => (
              <div key={i} style={card}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                  <strong style={{ fontSize: 20, color: theme.dataBlue }}>{odds(lad.price)}</strong>
                  <span style={{ fontSize: 13, color: theme.textSecondary }}>
                    hits {pct(lad.chance)} by our numbers · price implies {pct(lad.book_chance)}
                  </span>
                </div>
                {lad.legs.map((l) => <LegLine key={`${l.player}-${l.market}-${l.line}`} l={l} />)}
              </div>
            ))}
          </div>
          <div style={{ fontSize: 12, color: theme.textMuted, margin: '2px 0 22px', lineHeight: 1.5 }}>
            Combined prices assume separate games (legs multiply). Same-game legs need the book's SGP price.
            Prices move — check the slip before placing. Projections, not guarantees.
          </div>

          <h2 style={{ fontSize: 18, margin: '4px 0 6px' }}>Best alt lines</h2>
          <div style={{ fontSize: 13, color: theme.textSecondary, marginBottom: 10 }}>
            Every qualifying rung: our chance {data.rules ? `${pct(data.rules.min_chance)}+` : ''}, at least
            {data.rules ? ` ${pct(data.rules.min_edge)}` : ' a few points'} above what the price implies, {sport === 'nba' ? `${data.rules?.min_minutes ?? 20}+` : ''}
            {sport === 'nba' ? <>projected minutes, and not on a {data.rules?.blowout_spread ?? 10}+ point favorite (blowout risk).</> : <>and rushing markets for running backs only.</>}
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
                  <div style={{ color: theme.dataBlue }}>{l.ev > 0 ? '+' : ''}{Math.round(l.ev * 100)}%</div>
                  <div style={{ fontSize: 11, color: theme.textMuted }}>exp. return</div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
