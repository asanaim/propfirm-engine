import { Box, Button, Dialog } from "@mui/material";
import { lazy, Suspense, useEffect, useState } from "react";
import { usePermissions } from "react-admin";
import { useNavigate } from "react-router-dom";
import { ICONS, STROKE } from "./icons";
import { rememberHit } from "./places";
import { screensFor } from "./screens";

/** Whether a key press is Ctrl+K (or Cmd+K on a Mac). */
export function isOpenKey(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">): boolean {
  return (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k";
}

// the results and their lookups load on first open, outside the first download
const Results = lazy(async () => ({ default: (await import("./SearchResults")).Results }));

/** Ctrl+K search from any screen (rule AC06), plus a button in the top bar.
It opens near the top of the screen, as a command palette. */
export function CommandSearch() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const { permissions } = usePermissions<string[]>();
  const screens = screensFor(permissions ?? []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isOpenKey(e)) {
        e.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, []);
  return (
    <>
      <Button
        color="inherit"
        size="small"
        onClick={() => {
          setOpen(true);
        }}
        startIcon={<ICONS.search size={18} strokeWidth={STROKE} aria-hidden="true" />}
        sx={{ textTransform: "none", mr: 1 }}
      >
        Search <Box component="kbd" sx={{ ml: 1, opacity: 0.7, fontSize: 12 }}>Ctrl K</Box>
      </Button>
      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        fullWidth
        maxWidth="sm"
        sx={{ "& .MuiDialog-container": { alignItems: "flex-start" } }}
        slotProps={{ paper: { sx: { mt: "10vh" } } }}
      >
        {open ? (
          <Suspense fallback={null}>
            <Results
              screens={screens}
              onGo={(hit) => {
                setOpen(false);
                if (hit.group !== "Record") rememberHit({ ...hit, group: "Page" });
                void navigate(hit.path);
              }}
            />
          </Suspense>
        ) : null}
      </Dialog>
    </>
  );
}
