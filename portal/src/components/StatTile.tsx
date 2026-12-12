/** One figure of a statistics grid (`.stat-grid`): the trader's analysis and the account page (D-15.67). */
export function Tile({ label, value, tone, hint }: { label: string; value: string; tone?: "up" | "down" | undefined; hint?: string }) {
  return (
    <div className="stat-tile" title={hint}>
      <span className="muted">{label}</span>
      <strong className={tone === undefined ? undefined : `tone-${tone}`}>{value}</strong>
    </div>
  );
}
