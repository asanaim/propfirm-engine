import { Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle } from "@mui/material";
import { useEffect, useState } from "react";
import { onStepUp } from "./api";
import { stepUp } from "./auth";
import { useBackOffice } from "./context";

/** An approval refused for want of a recent second factor (step-up, RFC
9470) on any screen: offers to confirm it, then the action is tried again.
Screens keep showing their own error; this gives the way out of it. */
export function StepUpPrompt() {
  const { manager } = useBackOffice();
  const [message, setMessage] = useState<string | null>(null);
  useEffect(
    () =>
      onStepUp((err) => {
        setMessage(err.message);
      }),
    [],
  );
  return (
    <Dialog open={message !== null} onClose={() => { setMessage(null); }} aria-labelledby="step-up-title">
      <DialogTitle id="step-up-title">Confirm it is you</DialogTitle>
      <DialogContent>
        <DialogContentText>
          {message ?? ""}. Approvals need your second factor again; after it, try the action once more.
        </DialogContentText>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => { setMessage(null); }}>Not now</Button>
        <Button variant="contained" onClick={() => void stepUp(manager)}>
          Confirm it is you
        </Button>
      </DialogActions>
    </Dialog>
  );
}
