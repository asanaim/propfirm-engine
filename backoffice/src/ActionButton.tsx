import { Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, TextField } from "@mui/material";
import { useState } from "react";
import { useNotify, useRefresh } from "react-admin";
import { ApiError, handledStepUp, StepUpRequired } from "./api";
import { stepUp } from "./auth";
import { useBackOffice } from "./context";

/** A list the employee picks from beside the reason, sent as `field`: the
payout denial ground (D-15.47). */
export interface ActionChoice {
  field: string;
  label: string;
  options: { id: string; name: string }[];
}

/** One action on one record, always with a reason (the record keeps it).
An approval may need the second factor again: the button then offers it. */
export function ActionButton({
  label,
  path,
  extra = {},
  color = "primary",
  needsReason = true,
  field = "reason",
  fieldLabel = "Reason (kept with the record)",
  maxLength = 500, // the API's Reason
  choice,
  onDone,
}: {
  label: string;
  path: string;
  extra?: Record<string, unknown>;
  color?: "primary" | "error" | "inherit";
  needsReason?: boolean;
  field?: string;
  fieldLabel?: string;
  maxLength?: number;
  choice?: ActionChoice;
  onDone?: () => void;
}) {
  const { api, manager } = useBackOffice();
  const notify = useNotify();
  const refresh = useRefresh();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [needsStepUp, setNeedsStepUp] = useState(false);

  const send = async (): Promise<void> => {
    setBusy(true);
    try {
      const body = needsReason ? { ...extra, [field]: reason.trim() } : extra;
      await api.post(path, choice === undefined ? body : { ...body, [choice.field]: picked });
      notify(`${label}: done`, { type: "success" });
      setOpen(false);
      setReason("");
      setPicked("");
      refresh();
      onDone?.();
    } catch (e) {
      if (e instanceof StepUpRequired) {
        handledStepUp(e); // this dialog offers it, not the app-wide prompt
        setNeedsStepUp(true);
        setOpen(true);
      } else {
        notify(e instanceof ApiError ? e.message : `${label} failed`, { type: "error" });
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button
        size="small"
        variant="contained"
        color={color}
        onClick={() => {
          setNeedsStepUp(false);
          if (needsReason) setOpen(true);
          else void send();
        }}
      >
        {label}
      </Button>
      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        aria-labelledby={`${path}-title`}
      >
        <DialogTitle id={`${path}-title`}>{label}</DialogTitle>
        <DialogContent>
          {needsStepUp ? (
            <p>For an approval, confirm it is you with your authenticator code, then press the button again.</p>
          ) : (
            <>
              {choice === undefined ? null : (
                <TextField
                  select
                  fullWidth
                  margin="dense"
                  label={choice.label}
                  value={picked}
                  onChange={(e) => {
                    setPicked(e.target.value);
                  }}
                >
                  {choice.options.map((o) => (
                    <MenuItem key={o.id} value={o.id}>
                      {o.name}
                    </MenuItem>
                  ))}
                </TextField>
              )}
              <TextField
                autoFocus
                fullWidth
                multiline
                minRows={2}
                margin="dense"
                label={fieldLabel}
                value={reason}
                onChange={(e) => {
                  setReason(e.target.value);
                }}
                slotProps={{ htmlInput: { maxLength } }}
              />
            </>
          )}
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          {needsStepUp ? (
            <Button variant="contained" onClick={() => void stepUp(manager)}>
              Confirm it is you
            </Button>
          ) : (
            <Button variant="contained" color={color} disabled={busy || reason.trim() === "" || (choice !== undefined && picked === "")} onClick={() => void send()}>
              {label}
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </>
  );
}
