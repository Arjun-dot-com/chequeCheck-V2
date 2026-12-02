import { Bot, HelpCircle, Users } from "lucide-react";
import type { ActorRef, UploaderRef } from "../../api";
import { ROLE_LABEL } from "../../format";
import { Badge, Tooltip } from "../common/primitives";
import { Avatar } from "../layout/AppShell";

const roleLabel = (r: string | null | undefined) => (r ? (ROLE_LABEL as Record<string, string>)[r] ?? r : null);

/** Who performed an action, exactly as recorded at the time. Never invents a name: system actions say "System",
 *  shared role accounts say so, and events recorded before individual attribution say "not recorded". */
export function Person({ a, compact = false, showRole = true }: { a: ActorRef; compact?: boolean; showRole?: boolean }) {
  if (a.attribution === "system") {
    return <span className="inline-flex items-center gap-1.5 text-fg-muted"><Bot className="h-4 w-4" aria-hidden />System<span className="sr-only"> (automatic step)</span></span>;
  }
  if (a.attribution === "not_recorded") {
    return (
      <Tooltip content={a.note ?? "The person was not recorded for this event."}>
        <span tabIndex={0} className="inline-flex items-center gap-1.5 text-fg-muted">
          <HelpCircle className="h-4 w-4" aria-hidden />
          <span>Not recorded</span>
          <span className="font-mono text-xs text-fg-subtle">({a.username})</span>
        </span>
      </Tooltip>
    );
  }
  const shared = a.attribution === "shared_role";
  const name = a.name ?? a.username;
  return (
    <span className="inline-flex min-w-0 items-center gap-2">
      {!compact && <Avatar name={name} size={26} />}
      <span className="min-w-0">
        <span className="block truncate font-medium text-fg">{shared ? <>Shared account <span className="font-mono">{a.username}</span></> : name}</span>
        {!compact && (
          <span className="block truncate text-xs text-fg-subtle">
            {!shared && <span className="font-mono">{a.username}</span>}
            {showRole && roleLabel(a.role) && <>{!shared && " · "}{roleLabel(a.role)} at the time</>}
          </span>
        )}
      </span>
      {shared && (
        <Tooltip content={a.note ?? "A shared role account is not an identifiable individual."}>
          <span tabIndex={0}><Badge tone="warning" icon={Users}>not an individual</Badge></span>
        </Tooltip>
      )}
    </span>
  );
}

/** The uploader recorded on a cheque (Phase 8 snapshot), or the legacy account name. */
export function Uploader({ u }: { u: UploaderRef | null | undefined }) {
  if (!u) return <span className="text-fg-subtle">Not recorded</span>;
  const attribution = u.attribution === "account name only" ? "not_recorded" : u.kind === "shared_role" ? "shared_role" : u.user_id ? "individual" : "not_recorded";
  return <Person compact a={{ user_id: u.user_id ?? null, username: u.username, name: u.full_name ?? null, role: u.role ?? null,
    attribution: attribution as ActorRef["attribution"],
    note: attribution === "not_recorded" ? "Uploaded before individual attribution: only the account name was stored." : null }} />;
}
