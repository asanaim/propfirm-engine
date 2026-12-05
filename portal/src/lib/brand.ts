/** Brand customisation by tokens (rule AC30, D-15.18). The back office
approves a brand; the portal reads it from `/site/brand` and sets the
`--brand-*` tokens its style sheet reads. With no brand of its own the
response carries no tokens, nothing is set, and the built-in look applies. */

export interface Brand {
  name: string;
  ink: string;
  pip: string;
  paper: string;
  font: string;
  font_family: string;
  logo: string;
  logo_on_dark: string;
  /** null: the built-in look */
  tokens: Record<string, string> | null;
}

export const BUILT_IN: Brand = {
  name: "pipridge",
  ink: "#0f2b33",
  pip: "#f2a93b",
  paper: "#f8f7f3",
  font: "inter",
  font_family: "Inter Variable",
  logo: "/brand/logo.svg",
  logo_on_dark: "/brand/logo-on-dark.svg",
  tokens: null,
};

/** The style sheet tokens a brand sets (all in portal.css). */
export const TOKENS = ["ink", "ink-hover", "ink-deep", "pip", "pip-hover", "paper"] as const;

// the open licence fonts the portal serves itself; Inter is always loaded
const FONTS: Record<string, () => Promise<unknown>> = {
  manrope: () => import("@fontsource-variable/manrope"),
  "dm-sans": () => import("@fontsource-variable/dm-sans"),
  "ibm-plex-sans": () => import("@fontsource-variable/ibm-plex-sans"),
  "source-sans-3": () => import("@fontsource-variable/source-sans-3"),
  "nunito-sans": () => import("@fontsource-variable/nunito-sans"),
  "plus-jakarta-sans": () => import("@fontsource-variable/plus-jakarta-sans"),
};

const COLOUR = /^#[0-9a-f]{6}$/;
const SAFE_FAMILY = /^[A-Za-z0-9 ]{1,60}$/;

/** Set (or clear) the brand's tokens on `root`. Values are checked again
here: only colours and a plain font name ever reach the style sheet. */
export function applyBrand(brand: Brand, root: HTMLElement = document.documentElement): void {
  for (const token of TOKENS) {
    const value = brand.tokens?.[token];
    if (value !== undefined && COLOUR.test(value)) root.style.setProperty(`--brand-${token}`, value);
    else root.style.removeProperty(`--brand-${token}`);
  }
  if (brand.tokens !== null && brand.font in FONTS && SAFE_FAMILY.test(brand.font_family)) {
    root.style.setProperty("--brand-font", `"${brand.font_family}"`);
    void FONTS[brand.font]?.();
  } else {
    root.style.removeProperty("--brand-font");
  }
}
