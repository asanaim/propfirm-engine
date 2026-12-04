import { type ComponentProps, lazy, Suspense } from "react";

const Terrain = lazy(async () => ({ default: (await import("./Terrain")).Terrain }));

/** The decorative terrain, fetched after the first paint (it is not needed to
use the screen), with the CSS ridges shown until it arrives. Keeps the
first download within its budget (12 Nov 2026). */
export function LazyTerrain(props: ComponentProps<typeof Terrain>) {
  return (
    <Suspense fallback={<div className="menu-ridge-fallback" aria-hidden="true" />}>
      <Terrain {...props} />
    </Suspense>
  );
}
