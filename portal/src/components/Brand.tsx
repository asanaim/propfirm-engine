import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { applyBrand, type Brand, BUILT_IN } from "../lib/brand";

const BrandContext = createContext<Brand>(BUILT_IN);

/** The brand in force (rule AC30): read once, applied to the page. Until it
arrives, or if it cannot be read, the built-in look stays. */
export function BrandProvider({ children }: { children: ReactNode }) {
  const api = useApi();
  const [brand, setBrand] = useState<Brand>(BUILT_IN);
  useEffect(() => {
    let live = true;
    api.get<Brand>("/site/brand").then(
      (b) => {
        if (!live) return;
        applyBrand(b);
        setBrand(b);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  return <BrandContext.Provider value={brand}>{children}</BrandContext.Provider>;
}

export function useBrand(): Brand {
  return useContext(BrandContext);
}
