import { useMemo, useState } from "react";
import { Activity, KeyRound, RefreshCw, ShieldOff, ShieldCheck, UserCog, UserPlus, Users, X } from "lucide-react";
import { api, can, type ActivityEvent, type Role, type Session, type UserProfile } from "../api";
import { ROLE_LABEL, dateTime, rupees, shortId, timeAgo } from "../format";
import { useAsync, useDebounced } from "../hooks/useAsync";
import { navigate } from "../lib/router";
import { useToast } from "../context/ToastContext";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Badge, Card, CopyButton, EmptyState, InlineAlert, KeyValue, SelectInput, Skeleton, Tabs, TextArea, TextInput } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { Drawer, Modal } from "../components/common/overlays";
import { DataTable, SearchInput } from "../components/display/DataTable";
import { Avatar } from "../components/layout/AppShell";
import { Person } from "../components/display/Person";
import { actionIcon } from "../components/display/AuditBits";

const ROLES: Role[] = ["uploader", "reviewer", "checker", "bank_admin", "auditor"];

/** One-line, human-readable summary of what an event changed. Values come straight from the server record. */
export function eventDetail(e: ActivityEvent): string {
  const d = e.details ?? {};
  const b = e.before ?? {}, a = e.after ?? {};
  const v = (x: unknown) => (typeof x === "number" && /amount/.test(String(d.field)) ? rupees(x) : x === null || x === undefined ? "—" : typeof x === "object" ? JSON.stringify(x) : String(x));
  switch (e.action) {
    case "field.corrected": return `${d.field}: ${v((b as { value?: unknown }).value)} → ${v((a as { value?: unknown }).value)}${d.reason ? ` (${d.reason})` : ""}`;
    case "review.propose": return `proposed ${d.proposed_outcome}${d.reason ? ` — ${d.reason}` : ""}`;
    case "review.remark": return String(d.text ?? "");
    case "review.check_approve": case "review.check_reject": return `${d.proposed_outcome ?? ""}${d.reason ? ` — ${d.reason}` : ""}`;
    case "cheque.final_outcome": return String(d.outcome ?? "");
    case "cheque.decision": return `${d.outcome} via ${d.deciding_rule}${d.run ? ` (run ${d.run})` : ""}`;
    case "cheque.received": return `${d.mode ?? ""} mode${d.format_requested && d.format_requested !== "auto" ? `, format ${d.format_requested}` : ""}`;
    case "cheque.format_override": return `${(b as { format?: string }).format ?? "—"} (${(b as { status?: string }).status ?? "—"}) → ${(a as { format?: string }).format} — ${d.reason ?? ""}`;
    case "user.role_changed": return `role ${(b as { role?: string }).role} → ${(a as { role?: string }).role} — ${d.reason ?? ""}`;
    case "user.status_changed": return `status ${(b as { status?: string }).status} → ${(a as { status?: string }).status} — ${d.reason ?? ""}`;
    case "user.created": return `${(a as { full_name?: string }).full_name ?? ""} (${(a as { username?: string }).username}), ${(a as { role?: string }).role}`;
    case "user.profile_updated": return `${changed(b as Record<string, unknown>, a as Record<string, unknown>)}${d.reason ? ` — ${d.reason}` : ""}`;
    case "report.exported": return `PDF report`;
    default: return d.reason ? String(d.reason) : "";
  }
}

function creator(u: UserProfile | undefined, id: string): string {
  if (!u) return shortId(id);
  return u.full_name ?? `shared account ${u.username}`;
}

function changed(b: Record<string, unknown>, a: Record<string, unknown>): string {
  const keys = [...new Set([...Object.keys(b), ...Object.keys(a)])].filter((k) => JSON.stringify(b[k]) !== JSON.stringify(a[k]));
  return keys.map((k) => `${k}: ${b[k] ?? "—"} → ${a[k] ?? "—"}`).join("; ");
}

function subjectOf(e: ActivityEvent, users: Map<string, UserProfile>): string | null {
  if (e.entity_type === "user") { const u = users.get(e.entity_id); return u ? (u.full_name ?? u.username) : shortId(e.entity_id); }
  return null;
}

export function ActivityTable({ rows, loading, error, onRetry, users, caption, hidePerson = false }: {
  rows: ActivityEvent[] | null; loading: boolean; error: string | null; onRetry?: () => void; users: Map<string, UserProfile>; caption: string; hidePerson?: boolean;
}) {
  return (
    <DataTable caption={caption} rows={rows} loading={loading} error={error} onRetry={onRetry} rowKey={(e) => String(e.id)} pageSize={15}
      initialSort={{ key: "at", dir: "desc" }}
      onRowClick={(e) => e.cheque_id && navigate(`/cheque/${e.cheque_id}`)}
      columns={[
        { key: "cheque", header: "Cheque / subject", render: (e) => e.cheque_id
          ? <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(e.cheque_id)}</span>
          : <span className="text-xs text-fg-muted">{subjectOf(e, users) ? `User: ${subjectOf(e, users)}` : e.entity}</span> },
        { key: "action", header: "Action", sort: (e) => e.action_label, render: (e) => { const I = actionIcon(e.action); return <span className="flex items-center gap-1.5 whitespace-nowrap"><I className="h-4 w-4 text-fg-muted" />{e.action_label}</span>; } },
        ...(hidePerson ? [] : [{ key: "person", header: "Person", render: (e: ActivityEvent) => <Person a={e.actor} showRole={false} /> }]),
        { key: "role", header: "Role at the time", hideBelow: "md" as const, render: (e) => e.actor.role ? <Badge tone="neutral">{(ROLE_LABEL as Record<string, string>)[e.actor.role] ?? e.actor.role}</Badge> : <span className="text-xs text-fg-subtle">{e.actor.attribution === "system" ? "—" : "not recorded"}</span> },
        { key: "at", header: "Time", sort: (e) => e.at, render: (e) => <span className="tabular whitespace-nowrap text-fg-muted">{dateTime(e.at)}</span> },
        { key: "detail", header: "Details", hideBelow: "lg", render: (e) => <span className="line-clamp-2 max-w-[28rem] text-xs text-fg-muted">{eventDetail(e)}</span> },
      ]}
      empty={{ icon: Activity, title: "No recorded activity", description: "Actions appear here as soon as this person (or anyone, on the all-activity view) performs them." }} />
  );
}

function CreateUser({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const { toast } = useToast();
  const [f, setF] = useState({ username: "", full_name: "", email: "", role: "uploader" as Role, password: "", confirm: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const mismatch = f.confirm.length > 0 && f.confirm !== f.password;
  async function submit() {
    setBusy(true); setErr(null);
    try {
      const u = await api.createUser({ username: f.username.trim().toLowerCase(), full_name: f.full_name.trim(), email: f.email.trim() || null, role: f.role, password: f.password });
      toast("success", "User created", `${u.full_name} (${u.username}) · ${ROLE_LABEL[u.role]}`);
      setF({ username: "", full_name: "", email: "", role: "uploader", password: "", confirm: "" });
      onDone(); onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <Modal open={open} onClose={onClose} title="Add a user" icon={UserPlus} description="Create an individual account. Every action this person takes is recorded under their name."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button onClick={submit} loading={busy} disabled={!f.username || f.full_name.trim().length < 2 || f.password.length < 10 || f.password !== f.confirm}>Create user</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <TextInput label="Full name" required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
        <TextInput label="Username" required hint="a-z, 0-9, . _ - (not a role name)" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />
        <TextInput label="Email (optional)" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
        <SelectInput label="Role" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>{ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}</SelectInput>
        <TextInput label="Initial password" type="password" required hint="At least 10 characters; share it with the person securely" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="new-password" />
        <TextInput label="Confirm password" type="password" required error={mismatch ? "Passwords do not match" : undefined} value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} autoComplete="new-password" />
      </div>
      {err && <InlineAlert tone="danger" className="mt-4">{err}</InlineAlert>}
    </Modal>
  );
}

type AdminAction = { kind: "role" | "status" | "password"; user: UserProfile } | null;

function AdminDialog({ action, onClose, onDone }: { action: AdminAction; onClose: () => void; onDone: () => void }) {
  const { toast } = useToast();
  const [role, setRole] = useState<Role>("uploader");
  const [reason, setReason] = useState("");
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!action) return null;
  const u = action.user;
  const name = u.full_name ?? u.username;
  const disabling = action.kind === "status" && u.status === "active";
  async function go() {
    if (!action) return;
    setBusy(true); setErr(null);
    try {
      if (action.kind === "role") await api.setUserRole(u.user_id, role, reason);
      else if (action.kind === "status") await api.setUserStatus(u.user_id, disabling ? "disabled" : "active", reason);
      else await api.resetUserPassword(u.user_id, pw, reason);
      toast("success", "Change recorded", `${name}: recorded in the audit log under your name`);
      setReason(""); setPw(""); onDone(); onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const title = action.kind === "role" ? `Change role — ${name}` : action.kind === "status" ? `${disabling ? "Disable" : "Re-enable"} ${name}` : `Reset password — ${name}`;
  return (
    <Modal open onClose={onClose} title={title} icon={action.kind === "password" ? KeyRound : UserCog}
      description={action.kind === "status" && disabling ? "Disabled users cannot sign in, and their open sessions stop working immediately. Their history is kept." : "The change, the reason and your identity are written to the append-only audit log."}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button variant={disabling ? "danger" : "primary"} onClick={go} loading={busy} disabled={reason.trim().length < 3 || (action.kind === "password" && pw.length < 10)}>Confirm</Button></>}>
      <div className="space-y-3">
        {action.kind === "role" && <SelectInput label="New role" value={role} onChange={(e) => setRole(e.target.value as Role)}>{ROLES.map((r) => <option key={r} value={r} disabled={r === u.role}>{ROLE_LABEL[r]}{r === u.role ? " (current)" : ""}</option>)}</SelectInput>}
        {action.kind === "password" && <TextInput label="New password" type="password" hint="At least 10 characters" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />}
        <TextArea label="Reason" required rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
        {err && <InlineAlert tone="danger">{err}</InlineAlert>}
      </div>
    </Modal>
  );
}

function UserDrawer({ user, users, me, onClose, onAction }: { user: UserProfile | null; users: Map<string, UserProfile>; me: Session; onClose: () => void; onAction: (a: AdminAction) => void }) {
  const q = useAsync(() => (user ? api.userActivity(user.user_id) : Promise.resolve(null)), [user?.user_id]);
  const admin = can.usersAdmin(me.role);
  const self = user?.user_id === me.user_id;
  const shared = user?.kind === "shared_role";
  return (
    <Drawer open={!!user} onClose={onClose} width="max-w-4xl" title={user ? (user.full_name ?? `Shared account ${user.username}`) : ""}
      description={user ? `${ROLE_LABEL[user.role]} · ${user.username}` : undefined}
      footer={user && admin && !self ? (
        <div className="flex flex-wrap gap-2">
          {!shared && <Button variant="secondary" icon={UserCog} onClick={() => onAction({ kind: "role", user })}>Change role</Button>}
          <Button variant={user.status === "active" ? "danger-soft" : "secondary"} icon={user.status === "active" ? ShieldOff : ShieldCheck} onClick={() => onAction({ kind: "status", user })}>
            {user.status === "active" ? "Disable account" : "Re-enable account"}</Button>
          {!shared && <Button variant="secondary" icon={KeyRound} onClick={() => onAction({ kind: "password", user })}>Reset password</Button>}
        </div>) : undefined}>
      {user && (
        <div className="space-y-5">
          {shared && <InlineAlert tone="warning" title="Shared role account">Anyone holding this account's password acts as "{user.username}". Its actions are not attributable to an individual. Create individual accounts and set CHEQUECHECK_SHARED_ACCOUNTS=off.</InlineAlert>}
          <KeyValue cols={2} items={[
            { k: "Full name", v: user.full_name ?? "— (shared account)" },
            { k: "User ID", v: <span className="flex items-center gap-1 font-mono text-xs">{user.user_id}<CopyButton value={user.user_id} label="Copy user ID" /></span> },
            { k: "Username", v: user.username, mono: true },
            { k: "Role", v: ROLE_LABEL[user.role] },
            { k: "Email", v: user.email ?? "not provided" },
            { k: "Status", v: <Badge tone={user.status === "active" ? "success" : "danger"}>{user.status}</Badge> },
            { k: "Created", v: user.created_at ? `${dateTime(user.created_at)}${user.created_by_id ? ` by ${creator(users.get(user.created_by_id), user.created_by_id)}` : " (bootstrap / system)"}` : "not recorded" },
            { k: "Last sign-in", v: user.last_login_at ? dateTime(user.last_login_at) : "never / not recorded" },
          ]} />
          <div>
            <p className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-fg"><Activity className="h-4 w-4 text-fg-muted" />Activity history</p>
            <ActivityTable caption={`Actions performed by ${user.full_name ?? user.username}`} rows={q.data?.events ?? null} loading={q.loading} error={q.error} onRetry={q.reload} users={users} hidePerson />
            <p className="mt-2 text-xs text-fg-subtle">Shows events recorded with this user ID. Actions recorded before individual attribution existed carry only an account name and are not listed under any person.</p>
          </div>
        </div>
      )}
    </Drawer>
  );
}

export default function UsersPage({ s }: { s: Session }) {
  const users = useAsync(() => api.users(), []);
  const [tab, setTab] = useState("people");
  const [open, setOpen] = useState<UserProfile | null>(null);
  const [creating, setCreating] = useState(false);
  const [action, setAction] = useState<AdminAction>(null);
  const [search, setSearch] = useState("");
  const [person, setPersonFilter] = useState("all");
  const [act, setAct] = useState("all");
  const term = useDebounced(search.trim().toLowerCase());
  const activity = useAsync(() => (tab === "activity" ? api.activity({ limit: 1000 }) : Promise.resolve(null)), [tab]);
  const byId = useMemo(() => new Map((users.data ?? []).map((u) => [u.user_id, u])), [users.data]);
  const admin = can.usersAdmin(s.role);

  const peopleRows = users.data ? users.data.filter((u) => !term || [u.full_name, u.username, u.email, u.user_id, ROLE_LABEL[u.role]].some((x) => x?.toLowerCase().includes(term))) : null;
  const acts = useMemo(() => [...new Map((activity.data ?? []).map((e) => [e.action, e.action_label])).entries()].sort((a, b) => a[1].localeCompare(b[1])), [activity.data]);
  const actRows = activity.data ? activity.data.filter((e) =>
    (person === "all" || (person === "system" ? e.actor.attribution === "system" : person === "unrecorded" ? e.actor.attribution === "not_recorded" : e.actor.user_id === person)) &&
    (act === "all" || e.action === act) &&
    (!term || (e.cheque_id ?? "").toLowerCase().includes(term) || (e.actor.name ?? "").toLowerCase().includes(term) || e.actor.username.toLowerCase().includes(term))) : null;
  const refresh = () => { users.reload(); activity.reload(); };
  const individuals = (users.data ?? []).filter((u) => u.kind === "individual");

  return (
    <PageContainer wide>
      <PageHeader eyebrow="Accountability" title="Users" description="Everyone who can sign in to ChequeCheck, and who performed which action — taken from authenticated sessions and the append-only audit log."
        meta={users.data && <><Badge tone="accent" icon={Users}>{individuals.length} individual{individuals.length === 1 ? "" : "s"}</Badge>
          {users.data.length > individuals.length && <Badge tone="warning">{users.data.length - individuals.length} shared role account{users.data.length - individuals.length === 1 ? "" : "s"}</Badge>}</>}
        actions={<>
          <Button variant="secondary" icon={RefreshCw} onClick={refresh}>Refresh</Button>
          {admin && <Button icon={UserPlus} onClick={() => setCreating(true)}>Add user</Button>}
        </>} />
      {!admin && <ReadOnlyBanner what="user profiles and activity" />}
      {users.data && individuals.length === 0 && (
        <InlineAlert tone="warning" className="mb-5" title="No individual accounts yet">
          Only shared role accounts exist, so recorded actions cannot be tied to people. {admin ? "Use “Add user” to create an account for each person." : "Ask a Bank Admin to create individual accounts."}
        </InlineAlert>
      )}
      <div className="mb-4"><Tabs label="Users views" active={tab} onChange={setTab} tabs={[{ key: "people", label: "People", icon: Users }, { key: "activity", label: "Activity — who did what", icon: Activity }]} /></div>

      {tab === "people" ? (
        <Card bodyClassName="">
          <div className="border-b border-line-soft p-4"><SearchInput value={search} onChange={setSearch} placeholder="Name, username, email, user ID…" label="Search users" /></div>
          <DataTable caption="Users" rows={peopleRows} loading={users.loading} error={users.error} onRetry={users.reload} rowKey={(u) => u.user_id}
            onRowClick={setOpen} selectedKey={open?.user_id ?? null} pageSize={20}
            columns={[
              { key: "name", header: "Person", sort: (u) => (u.full_name ?? u.username).toLowerCase(), render: (u) => (
                <span className="flex items-center gap-2.5"><Avatar name={u.full_name ?? u.username} size={30} />
                  <span><span className="block font-medium text-fg">{u.full_name ?? "Shared role account"}</span>
                    <span className="block font-mono text-xs text-fg-subtle">{u.username}</span></span>
                  {u.kind === "shared_role" && <Badge tone="warning">not an individual</Badge>}
                </span>) },
              { key: "id", header: "User ID", hideBelow: "lg", render: (u) => <span className="flex items-center font-mono text-xs text-fg-muted">{shortId(u.user_id)}<CopyButton value={u.user_id} label="Copy user ID" /></span> },
              { key: "role", header: "Role", sort: (u) => u.role, render: (u) => <Badge tone="accent">{ROLE_LABEL[u.role]}</Badge> },
              { key: "email", header: "Email", hideBelow: "md", render: (u) => <span className="text-fg-muted">{u.email ?? "—"}</span> },
              { key: "status", header: "Status", sort: (u) => u.status, render: (u) => <Badge tone={u.status === "active" ? "success" : "danger"}>{u.status}</Badge> },
              { key: "last", header: "Last activity", hideBelow: "md", sort: (u) => u.last_activity_at ?? "", render: (u) => <span className="tabular text-fg-muted">{u.last_activity_at ? timeAgo(u.last_activity_at) : "—"}</span> },
              { key: "events", header: "Actions", align: "right", sort: (u) => u.event_count ?? 0, render: (u) => <span className="tabular">{u.event_count ?? 0}</span> },
            ]}
            empty={{ icon: Users, title: "No users found" }} />
        </Card>
      ) : (
        <Card bodyClassName="">
          <div className="grid gap-3 border-b border-line-soft p-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2"><SearchInput className="!max-w-none" value={search} onChange={setSearch} placeholder="Cheque ID or person…" label="Search activity" /></div>
            <SelectInput aria-label="Person" value={person} onChange={(e) => setPersonFilter(e.target.value)}>
              <option value="all">Everyone</option>
              {(users.data ?? []).map((u) => <option key={u.user_id} value={u.user_id}>{u.full_name ?? `${u.username} (shared)`}</option>)}
              <option value="system">System (automatic)</option>
              <option value="unrecorded">Not recorded (before attribution)</option>
            </SelectInput>
            <SelectInput aria-label="Action" value={act} onChange={(e) => setAct(e.target.value)}><option value="all">All actions</option>{acts.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</SelectInput>
          </div>
          {(person !== "all" || act !== "all" || term) && (
            <div className="flex items-center gap-2 border-b border-line-soft px-4 py-2 text-[13px] text-fg-muted">
              Showing <span className="tabular font-semibold text-fg">{actRows?.length ?? 0}</span> of {activity.data?.length ?? 0} events
              <Button size="sm" variant="ghost" icon={X} onClick={() => { setPersonFilter("all"); setAct("all"); setSearch(""); }}>Clear filters</Button>
            </div>
          )}
          {activity.loading && !activity.data ? <div className="p-4"><Skeleton className="h-40" /></div> :
            <ActivityTable caption="All recorded activity" rows={actRows} loading={activity.loading} error={activity.error} onRetry={activity.reload} users={byId} />}
        </Card>
      )}
      {!users.loading && users.error && <EmptyState title="Users could not be loaded" description={users.error} />}
      <UserDrawer user={open} users={byId} me={s} onClose={() => setOpen(null)} onAction={setAction} />
      <CreateUser open={creating} onClose={() => setCreating(false)} onDone={refresh} />
      <AdminDialog action={action} onClose={() => setAction(null)} onDone={() => { refresh(); setOpen(null); }} />
    </PageContainer>
  );
}
