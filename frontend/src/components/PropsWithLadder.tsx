import { useSearchParams } from 'react-router-dom';
import PropsExplorer from './PropsExplorer';
import LadderBuilder from './LadderBuilder';
import SegmentedToggle from './SegmentedToggle';
import useIsMobile from '../hooks/useIsMobile';

/** NBA / NFL Props: the line-shopping grid, with the Ladder Builder as a
 *  second tab (?view=ladder links straight to it). */
export default function PropsWithLadder({ sport, title, fetcher, ladderFetcher }: {
  sport: 'nba' | 'nfl';
  title: string;
  fetcher: (params: Record<string, any>) => Promise<any>;
  ladderFetcher: (book: 'fanduel' | 'draftkings' | 'betmgm') => Promise<any>;
}) {
  const isMobile = useIsMobile();
  const [params, setParams] = useSearchParams();
  const view = params.get('view') === 'ladder' ? 'ladder' : 'lines';
  const toggle = (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: isMobile ? '16px 16px 0' : '20px 24px 0' }}>
      <SegmentedToggle
        value={view}
        onChange={(v: 'lines' | 'ladder') => setParams(v === 'ladder' ? { view: 'ladder' } : {}, { replace: true })}
        options={[{ value: 'lines', label: 'Lines' }, { value: 'ladder', label: 'Ladder builder' }]}
        fullWidth={isMobile}
      />
    </div>
  );
  return (
    <>
      {toggle}
      {view === 'ladder'
        ? <LadderBuilder sport={sport} fetcher={ladderFetcher} />
        : <PropsExplorer fetcher={fetcher} title={title} sport={sport} />}
    </>
  );
}
