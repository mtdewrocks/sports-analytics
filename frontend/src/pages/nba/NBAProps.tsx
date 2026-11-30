import PropsWithLadder from '../../components/PropsWithLadder';
import { getNBALadder, getNBAProps } from '../../api/nba';

// The shared line-shopping grid (same get_props.py pipeline as MLB and NFL),
// with the Ladder Builder as a second tab.
export default function NBAProps() {
  return <PropsWithLadder sport="nba" title="NBA Props" fetcher={getNBAProps} ladderFetcher={getNBALadder} />;
}
