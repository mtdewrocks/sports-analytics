import LadderBuilder from '../../components/LadderBuilder';
import { getNBALadder } from '../../api/nba';

/** Standalone NBA Ladder Builder (also a tab on NBA Props). */
export default function NBALadder() {
  return <LadderBuilder sport="nba" fetcher={getNBALadder} />;
}
