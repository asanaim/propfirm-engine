import { Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, TextField } from "@mui/material";
import { useState, type ReactNode } from "react";
import { useNotify, useRefresh } from "react-admin";
import { ApiError, handledStepUp, StepUpRequired } from "../api";
import { stepUp } from "../auth";
import { useBackOffice } from "../context";

/** The Office forms for the staff directory (D-15.149): add a member, ask
for a new level or tier (up or down), move to another team or lead. Each
sends the API's own request, which keeps its rules: the person who asks
never approves, an admin approves levels and tiers (two owners for an
admin's or owner's tier), and the member's Keycloak login exists first. */

export const SECTIONS = ["support", "kyc", "risk", "payouts", "integrity", "product", "marketing", "it"] as const;
export type Section = (typeof SECTIONS)[number];
export const KINDS = ["staff", "apprentice", "contractor"] as const;
export type Kind = (typeof KINDS)[number];

export const LEVELS: { id: number; name: string }[] = [
  { id: 0, name: "T0 Apprentice" },
  { id: 1, name: "T1 Associate" },
  { id: 2, name: "T2 Specialist" },
  { id: 3, name: "T3 Team lead" },
];
export const TIERS: { id: number; name: string }[] = [
  { id: 1, name: "T1 Associate" },
  { id: 2, name: "T2 Specialist" },
  { id: 3, name: "T3 Team lead" },
  { id: 4, name: "T4 Admin" },
  { id: 5, name: "T5 Owner" },
];

/** A day typed as yyyy-mm-dd, as the end of that day in the browser's time,
in milliseconds; null when empty or not a day. */
export function dayEnd(text: string): number | null {
  const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text.trim());
  if (found === null) return null;
  const at = new Date(Number(found[1]), Number(found[2]) - 1, Number(found[3]), 23, 59, 59, 999);
  return Number.isNaN(at.getTime()) || at.getDate() !== Number(found[3]) ? null : at.getTime();
}

export interface Joiner {
  subject: string;
  name: string;
  email: string;
  kind: Kind;
  team: string;
  lead: string;
  mentor: string;
  ends: string;
  section: Section | "";
  level: number | "";
  tier: number | "";
  reason: string;
}

export const NO_JOINER: Joiner = { subject: "", name: "", email: "", kind: "staff", team: "", lead: "", mentor: "", ends: "", section: "", level: "", tier: "", reason: "" };

/** The `POST /staff/members` body, leaving out what is not set. A section
level is asked for in the chosen section; the team is that section unless
another is typed. */
export function joinerBody(j: Joiner): Record<string, unknown> {
  const body: Record<string, unknown> = { subject: j.subject.trim(), name: j.name.trim(), kind: j.kind, reason: j.reason.trim() };
  const team = j.team.trim() || j.section;
  if (j.email.trim()) body.email = j.email.trim();
  if (team) body.team = team;
  if (j.lead.trim()) body.lead = j.lead.trim().toUpperCase();
  if (j.kind === "apprentice" && j.mentor.trim()) body.mentor = j.mentor.trim().toUpperCase();
  const ends = dayEnd(j.ends);
  if (j.kind !== "staff" && ends !== null) body.ends_at = ends;
  // an apprentice is T0 in the section they learn in; others take the level chosen
  if (j.section !== "" && j.kind === "apprentice") body.sections = { [j.section]: 0 };
  else if (j.section !== "" && j.level !== "") body.sections = { [j.section]: j.level };
  if (j.kind === "staff" && j.tier !== "") body.tier = j.tier;
  return body;
}

/** What a joiner still lacks before it can be sent (empty: ready). */
export function joinerMissing(j: Joiner): string[] {
  const missing: string[] = [];
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(j.subject.trim())) missing.push("login id");
  if (!j.name.trim()) missing.push("name");
  if (j.kind === "apprentice" && !/^(STF|APP)\d{8}$/i.test(j.mentor.trim())) missing.push("mentor");
  if (j.kind === "contractor" && !/^(STF|APP)\d{8}$/i.test(j.lead.trim())) missing.push("sponsor (lead)");
  if (j.kind !== "staff" && dayEnd(j.ends) === null) missing.push("end date");
  if (j.lead.trim() && !/^(STF|APP)\d{8}$/i.test(j.lead.trim())) missing.push("lead as a staff id");
  if (!j.reason.trim()) missing.push("reason");
  return missing;
}

/** The `POST /staff/grants` body for a new level in one section, or a new
firm-wide tier; approved, it replaces the one in force, higher or lower. */
export function levelBody(sid: string, what: "level" | "tier", section: Section | "", value: number | "", reason: string): Record<string, unknown> | null {
  if (value === "" || !reason.trim()) return null;
  if (what === "level") {
    if (section === "") return null;
    return { sid, grant: "level", value: `${section}:${String(value)}`, reason: reason.trim() };
  }
  return { sid, grant: "tier", value, reason: reason.trim() };
}

/** The `POST /staff/members/{sid}/move` body; null until something changes. */
export function moveBody(team: string, lead: string, reason: string, current: { team?: string | null; lead?: string | null }): Record<string, unknown> | null {
  const t = team.trim();
  const l = lead.trim().toUpperCase();
  if (!reason.trim() || (l !== "" && !/^(STF|APP)\d{8}$/.test(l))) return null;
  const newTeam = t === "" ? (current.team ?? null) : t;
  const newLead = l === "" ? (current.lead ?? null) : l;
  if (newTeam === (current.team ?? null) && newLead === (current.lead ?? null)) return null;
  return { team: newTeam, lead: newLead, reason: reason.trim() };
}

/** The `POST /staff/members/{sid}/graduate` body: the graduate's own new
Keycloak login (never the apprentice's), an optional work email and the
reason; null until the login id and the reason are given. */
export function graduateBody(subject: string, email: string, reason: string, apprenticeLogin: string | null): Record<string, unknown> | null {
  const login = subject.trim();
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(login) || reason.trim() === "") return null;
  if (apprenticeLogin !== null && login === apprenticeLogin) return null;
  const body: Record<string, unknown> = { subject: login, reason: reason.trim() };
  if (email.trim()) body.email = email.trim();
  return body;
}

function FormDialog({ label, title, children, body, path, note }: { label: string; title: string; children: ReactNode; body: Record<string, unknown> | null; path: string; note: string }) {
  const { api, manager } = useBackOffice();
  const notify = useNotify();
  const refresh = useRefresh();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  // an approval (graduation) may need the second factor again: offered here
  const [needsStepUp, setNeedsStepUp] = useState(false);
  const send = async () => {
    if (body === null) return;
    setBusy(true);
    try {
      await api.post(path, body);
      notify(`${title}: sent`, { type: "success" });
      setOpen(false);
      refresh();
    } catch (e) {
      if (e instanceof StepUpRequired) {
        handledStepUp(e); // this dialog offers it, not the app-wide prompt
        setNeedsStepUp(true);
      } else {
        notify(e instanceof ApiError ? e.message : `${title} failed`, { type: "error" });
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
        onClick={() => {
          setNeedsStepUp(false);
          setOpen(true);
        }}
      >
        {label}
      </Button>
      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        aria-labelledby={`${path}-form`}
        fullWidth
      >
        <DialogTitle id={`${path}-form`}>{title}</DialogTitle>
        <DialogContent>
          <p>{note}</p>
          {needsStepUp ? <p>For an approval, confirm it is you with your authenticator code, then press the button again.</p> : null}
          <Stack spacing={1}>{children}</Stack>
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
            <Button
              onClick={() => {
                setNeedsStepUp(false);
                void stepUp(manager);
              }}
            >
              Confirm it is you
            </Button>
          ) : null}
          <Button variant="contained" disabled={busy || body === null} onClick={() => void send()}>
            {label}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}

function Pick<T extends string | number>({ label, value, options, onChange, empty }: { label: string; value: T | ""; options: { id: T; name: string }[]; onChange: (v: T | "") => void; empty?: string }) {
  return (
    <TextField
      select
      fullWidth
      margin="dense"
      label={label}
      value={value}
      onChange={(e) => {
        const raw = e.target.value;
        const found = options.find((o) => String(o.id) === raw);
        onChange(found === undefined ? "" : found.id);
      }}
    >
      {empty === undefined ? null : <MenuItem value="">{empty}</MenuItem>}
      {options.map((o) => (
        <MenuItem key={String(o.id)} value={String(o.id)}>
          {o.name}
        </MenuItem>
      ))}
    </TextField>
  );
}

function Text({ label, value, onChange, help, max = 200 }: { label: string; value: string; onChange: (v: string) => void; help?: string | undefined; max?: number }) {
  return (
    <TextField
      fullWidth
      margin="dense"
      label={label}
      value={value}
      helperText={help}
      onChange={(e) => {
        onChange(e.target.value);
      }}
      slotProps={{ htmlInput: { maxLength: max } }}
    />
  );
}

const sectionOptions = SECTIONS.map((s) => ({ id: s, name: s }));

/** Add staff (T3 and above): the record for a login made in Keycloak. */
export function AddStaffButton() {
  const [j, setJ] = useState<Joiner>(NO_JOINER);
  const set = (change: Partial<Joiner>) => {
    setJ((old) => ({ ...old, ...change }));
  };
  const missing = joinerMissing(j);
  return (
    <FormDialog
      label="Add staff"
      title="Add a member of staff"
      path="/staff/members"
      body={missing.length === 0 ? joinerBody(j) : null}
      note="Make the person's login in Keycloak first and copy its user id here. The level asked for waits for an admin's approval, never yours."
    >
      <Text label="Keycloak user id" value={j.subject} onChange={(v) => { set({ subject: v }); }} max={64} />
      <Text label="Full name" value={j.name} onChange={(v) => { set({ name: v }); }} />
      <Text label="Work email (optional)" value={j.email} onChange={(v) => { set({ email: v }); }} />
      <Pick label="Kind" value={j.kind} options={KINDS.map((k) => ({ id: k, name: k }))} onChange={(v) => { set({ kind: v === "" ? "staff" : v }); }} />
      <Pick label="Section" value={j.section} options={sectionOptions} empty="None yet" onChange={(v) => { set({ section: v }); }} />
      {j.kind === "apprentice" ? null : <Pick label="Level in that section" value={j.level} options={LEVELS.filter((l) => l.id >= 1)} empty="None yet" onChange={(v) => { set({ level: v }); }} />}
      {j.kind === "staff" ? <Pick label="Firm-wide tier (optional)" value={j.tier} options={TIERS} empty="None" onChange={(v) => { set({ tier: v }); }} /> : null}
      <Text label="Team (optional; the section when empty)" value={j.team} onChange={(v) => { set({ team: v }); }} max={100} />
      <Text label={j.kind === "contractor" ? "Sponsor's staff id" : "Lead's staff id (optional)"} value={j.lead} onChange={(v) => { set({ lead: v }); }} max={11} />
      {j.kind === "apprentice" ? <Text label="Mentor's staff id (T2 or T3)" value={j.mentor} onChange={(v) => { set({ mentor: v }); }} max={11} /> : null}
      {j.kind === "staff" ? null : <Text label="Last day (yyyy-mm-dd)" value={j.ends} onChange={(v) => { set({ ends: v }); }} help={j.kind === "apprentice" ? "3 to 6 months ahead" : undefined} max={10} />}
      <Text label="Reason (kept with the record)" value={j.reason} onChange={(v) => { set({ reason: v }); }} max={500} />
      {missing.length > 0 ? <p className="muted">Still needed: {missing.join(", ")}.</p> : null}
    </FormDialog>
  );
}

/** Ask for a new level in one section, or a new firm-wide tier, higher or
lower: approved by someone else, it replaces the one in force. */
export function ChangeLevelButton({ sid, kind }: { sid: string; kind: string }) {
  const [what, setWhat] = useState<"level" | "tier">("level");
  const [section, setSection] = useState<Section | "">("");
  const [value, setValue] = useState<number | "">("");
  const [reason, setReason] = useState("");
  const levels = kind === "apprentice" ? LEVELS.filter((l) => l.id === 0) : kind === "contractor" ? LEVELS.filter((l) => l.id >= 1 && l.id <= 2) : LEVELS.filter((l) => l.id >= 1);
  const tiers = kind === "contractor" ? TIERS.filter((t) => t.id <= 2) : TIERS;
  return (
    <FormDialog
      label="Change level"
      title={`Change the level of ${sid}`}
      path="/staff/grants"
      body={levelBody(sid, what, section, value, reason)}
      note="Up or down: once someone else approves it (an admin; two owners for an admin's or owner's tier), it replaces the one in force. To end a level without a new one, revoke it below."
    >
      <Pick label="What changes" value={what} options={[{ id: "level", name: "A level in one section" }, { id: "tier", name: "The firm-wide tier" }]} onChange={(v) => { setWhat(v === "" ? "level" : v); setValue(""); }} />
      {what === "level" ? <Pick label="Section" value={section} options={sectionOptions} onChange={setSection} /> : null}
      <Pick label={what === "level" ? "New level" : "New tier"} value={value} options={what === "level" ? levels : tiers} onChange={setValue} />
      <Text label="Reason (kept with the record)" value={reason} onChange={setReason} max={500} />
    </FormDialog>
  );
}

/** Move to another team or lead. Roles that no longer fit are revoked as
their own changes; a move to another section needs an admin. */
export function MoveButton({ sid, team, lead }: { sid: string; team: string | null; lead: string | null }) {
  const [newTeam, setNewTeam] = useState("");
  const [newLead, setNewLead] = useState("");
  const [reason, setReason] = useState("");
  return (
    <FormDialog
      label="Move"
      title={`Move ${sid}`}
      path={`/staff/members/${sid}/move`}
      body={moveBody(newTeam, newLead, reason, { team, lead })}
      note={`Now: team ${team ?? "none"}, lead ${lead ?? "none"}. Leave a field empty to keep it.`}
    >
      <Pick label="New team (a section)" value={SECTIONS.includes(newTeam as Section) ? (newTeam as Section) : ""} options={sectionOptions} empty="Keep or type below" onChange={(v) => { setNewTeam(v); }} />
      <Text label="Or another team name" value={newTeam} onChange={setNewTeam} max={100} />
      <Text label="New lead's staff id" value={newLead} onChange={setNewLead} max={11} />
      <Text label="Reason (kept with the record)" value={reason} onChange={setReason} max={500} />
    </FormDialog>
  );
}

/** Graduate a recommended apprentice (an admin, never the mentor who
recommended): a new T1 staff record on its own login, made in Keycloak
first. Each section learnt needs its course passed; the level there then
waits for a second approver. An approval: the second factor is asked again. */
export function GraduateButton({ sid, apprenticeLogin }: { sid: string; apprenticeLogin: string | null }) {
  const [subject, setSubject] = useState("");
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  return (
    <FormDialog
      label="Graduate"
      title={`Graduate ${sid}`}
      path={`/staff/members/${sid}/graduate`}
      body={graduateBody(subject, email, reason, apprenticeLogin)}
      note="Make the graduate's new staff login in Keycloak first (not the apprentice's login) and copy its user id here. The section learnt needs its course passed (Training below); the T1 level there then waits for another approver."
    >
      <Text label="New Keycloak user id" value={subject} onChange={setSubject} max={64} />
      <Text label="Work email (optional)" value={email} onChange={setEmail} />
      <Text label="Reason (kept with the record)" value={reason} onChange={setReason} max={500} />
    </FormDialog>
  );
}
