import { asset } from "@/lib/site";

const SIZES = { xs: "h-4 w-4", sm: "h-5 w-5", md: "h-8 w-8", lg: "h-14 w-14" } as const;

/** A team's logo exactly as VLR shows it: its dark-mode version on the dark theme and its normal
 *  version on the light theme (both images are in the page; CSS shows the one for the current theme).
 *  Without a logo file: the team's tag in a small box. */
export function TeamLogo({ logo, logoLight, name, tag, size = "md", className = "" }: {
  logo?: string | null;
  logoLight?: string | null;
  name: string;
  tag?: string | null;
  size?: keyof typeof SIZES;
  className?: string;
}) {
  const box = `${SIZES[size]} inline-flex shrink-0 ${className}`;
  const onLight = logoLight ?? logo;
  if (logo && onLight) {
    const img = "h-full w-full object-contain";
    return (
      <span className={box}>
        {/* Plain <img>: the site is a static export, so there is no image optimiser to route through. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={asset(logo)} alt={`${name} logo`} loading="lazy" decoding="async"
             className={`${img} light:hidden`} />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={asset(onLight)} alt={`${name} logo`} loading="lazy" decoding="async"
             className={`${img} hidden light:block`} />
      </span>
    );
  }
  const label = (tag || name).slice(0, 3).toUpperCase();
  return (
    <span aria-hidden className={`${box} items-center justify-center border border-line bg-panel-2 font-mono text-[0.55em] text-mute`}>
      {size === "sm" || size === "xs" ? label.slice(0, 1) : label}
    </span>
  );
}
