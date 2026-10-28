import Link from "next/link";
import { Panel } from "@/components/bits";
import { getTeams } from "@/lib/data";
import { REGION_LABEL, shortDate } from "@/lib/format";

export const metadata = { title: "Teams · valo-predict" };

export default function TeamsPage() {
  const teams = getTeams().teams;
  return (
    <div className="space-y-6">
      <div>
        <p className="label">Teams</p>
        <h1 className="mt-2 text-3xl font-semibold">Ratings.</h1>
        <p className="mt-2 max-w-2xl text-mute">
          Elo rating from every map played since 2023. Ratings for teams with fewer than 40 maps are still mostly
          the starting guess. Cross-region comparisons are approximate: teams from different regions only meet at
          international events.
        </p>
      </div>
      <Panel>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-sm">
            <thead className="text-left">
              <tr>{["#", "Team", "Region", "Rating", "Last 10", "Last played"].map((h) =>
                <th key={h} className="label pb-2 font-normal">{h}</th>)}</tr>
            </thead>
            <tbody>
              {teams.map((t) => (
                <tr key={t.team_id} className="border-t border-line">
                  <td className="num py-2 pr-3 text-faint">{t.rating_rank}</td>
                  <td className="py-2 pr-3 font-medium">
                    <Link href={`/teams/${t.team_id}/`} className="hover:text-a">{t.name}</Link>
                    {!t.reliable && <span className="ml-2 text-xs text-warn" title="Fewer than 40 maps">new</span>}
                  </td>
                  <td className="py-2 pr-3 text-mute">{t.region ? REGION_LABEL[t.region] : "–"}</td>
                  <td className="num py-2 pr-3">{t.rating.toFixed(0)}</td>
                  <td className="py-2 pr-3">
                    <span className="flex gap-1" aria-label="Last 10 series, newest first">
                      {t.recent_form.map((f) => (
                        <i key={f.match_id} title={`${f.won ? "W" : "L"} ${f.score}`}
                           className={`inline-block h-2.5 w-2.5 ${f.won ? "bg-a" : "bg-b/70"}`} />
                      ))}
                    </span>
                  </td>
                  <td className="num py-2 text-mute">{t.last_played ? shortDate(t.last_played) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
