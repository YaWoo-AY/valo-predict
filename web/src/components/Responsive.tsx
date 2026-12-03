import type { ReactNode } from "react";

/** Two renderings of the same thing: `wide` from the sm breakpoint up, `narrow` on phones.
 *  Used for SVG charts, whose text would otherwise shrink with the drawing on a small screen. */
export function Responsive({ wide, narrow }: { wide: ReactNode; narrow: ReactNode }) {
  return (
    <>
      <div className="hidden sm:block">{wide}</div>
      <div className="sm:hidden">{narrow}</div>
    </>
  );
}
