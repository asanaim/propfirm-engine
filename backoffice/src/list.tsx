import { Button, Dialog, DialogContent, DialogTitle, IconButton, InputAdornment, Stack, TextField, Typography } from "@mui/material";
import { Plus, Search, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";

/** The list screen pattern (rule AC29, D-15.19): every list shows its rows
in a table, with a search box and, where staff create records, an Add New
button that opens the form in a popup. One layout on every screen. */

/** Whether `text` holds every word of `query`, case ignored. */
export function matches(text: string, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter((w) => w !== "");
  const hay = text.toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** Rows filtered by a search box. `text(row)`: what a search looks in. The
rows are those already read: a search never asks the server again. */
export function useSearch<T>(rows: readonly T[] | null, text: (row: T) => string): { query: string; setQuery: (q: string) => void; shown: T[] } {
  const [query, setQuery] = useState("");
  const shown = useMemo(() => (rows ?? []).filter((r) => matches(text(r), query)), [rows, query, text]);
  return { query, setQuery, shown };
}

/** The values of a row joined for searching. */
export function searchText(...values: (string | number | null | undefined)[]): string {
  return values.filter((v) => v !== null && v !== undefined).join(" ");
}

/** The right side of a list's header: its search box, and Add New. */
export function ListActions({ label, query, onQuery, addLabel, onAdd }: { label: string; query: string; onQuery: (q: string) => void; addLabel?: string; onAdd?: () => void }) {
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: "center", flexWrap: "wrap", rowGap: 1 }}>
      <TextField
        size="small"
        type="search"
        placeholder="Search"
        value={query}
        onChange={(e) => {
          onQuery(e.target.value);
        }}
        slotProps={{
          htmlInput: { "aria-label": `Search ${label}` },
          input: { startAdornment: <InputAdornment position="start"><Search size={16} aria-hidden="true" /></InputAdornment> },
        }}
        sx={{ width: 220 }}
      />
      {onAdd === undefined ? null : (
        <Button variant="contained" startIcon={<Plus size={16} aria-hidden="true" />} onClick={onAdd}>
          {addLabel ?? "Add New"}
        </Button>
      )}
    </Stack>
  );
}

/** A note under a list when the search finds nothing. */
export function NoMatch({ query, shown, total }: { query: string; shown: number; total: number }) {
  if (query.trim() === "" || shown > 0 || total === 0) return null;
  return <Typography color="text.secondary" sx={{ py: 1 }}>Nothing matches “{query.trim()}”.</Typography>;
}

/** The popup a list's create or edit form opens in. */
export function FormDialog({ open, title, subheader, onClose, children }: { open: boolean; title: string; subheader?: string; onClose: () => void; children: ReactNode }) {
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm" aria-labelledby="form-dialog-title">
      <DialogTitle id="form-dialog-title" sx={{ pr: 6 }}>
        {title}
        {subheader === undefined ? null : <Typography variant="body2" color="text.secondary">{subheader}</Typography>}
        <IconButton aria-label="Close" onClick={onClose} sx={{ position: "absolute", right: 8, top: 8 }}>
          <X size={18} aria-hidden="true" />
        </IconButton>
      </DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>{children}</Stack>
      </DialogContent>
    </Dialog>
  );
}
