import { getTeams } from "@/lib/data";
import { shortDate } from "@/lib/format";
import { preview } from "@/lib/site";
import { PlayersClient, type Row } from "./PlayersClient";

export const metadata = preview("Players · valo-predict",
  "Pro Valorant player stats across every VCT partnered team: rating, ACS, K/D, KAST, ADR and first kills.",
  "/players/");

/** Players need this many tier 1 maps in the window to be ranked, so a few hot maps don't top the table. */
const MIN_MAPS = 15;

export default function PlayersPage() {
  const file = getTeams();
  const rows: Row[] = file.teams.flatMap((t) =>
    (t.players ?? [])
      .filter((p) => p.in_roster && p.maps >= MIN_MAPS)
      .map((p) => ({ ...p, team_id: t.team_id, team: t.name, team_tag: t.tag, region: t.region, logo: t.logo ?? null, logo_light: t.logo_light ?? null })));

  return (
    <div className="space-y-6">
      <div>
        <p className="label">Players</p>
        <h1 className="mt-2 text-3xl font-semibold">Who&apos;s carrying.</h1>
        <p className="mt-2 max-w-2xl text-mute">
          Current lineups of every VCT partnered team, from tier 1 maps
          {file.stats_since ? <> since {shortDate(file.stats_since)}</> : null}. At least {MIN_MAPS} maps to be
          listed. Click a column to sort.
        </p>
      </div>
      <PlayersClient rows={rows} />
    </div>
  );
}
