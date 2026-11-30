import PropsWithLadder from '../../components/PropsWithLadder';
import { getNFLLadder, getNFLProps } from '../../api/nfl';

export default function NFLProps() {
  return <PropsWithLadder sport="nfl" title="NFL Props" fetcher={getNFLProps} ladderFetcher={getNFLLadder} />;
}
