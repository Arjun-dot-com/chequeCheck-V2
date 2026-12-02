// Role-specific navigation. Only routes backed by real endpoints appear; visibility is a convenience —
// the backend (core/auth.py PERMISSIONS) remains the only security boundary.
import {
  LayoutDashboard, Upload, FileText, Loader, ClipboardCheck, Undo2, Hourglass, CheckCheck, ShieldCheck, History,
  Gavel, ScrollText, Cpu, Landmark, Settings, Users, type LucideIcon,
} from "lucide-react";
import type { Role } from "../api";

export interface NavItem { label: string; to: string; icon: LucideIcon; /** query `view` to match for active state */ view?: string }
export interface NavGroup { label: string; items: NavItem[] }

const settings: NavItem = { label: "Profile & settings", to: "/settings", icon: Settings };

export const NAV: Record<Role, NavGroup[]> = {
  uploader: [
    { label: "Workspace", items: [
      { label: "Dashboard", to: "/", icon: LayoutDashboard },
      { label: "Upload cheque", to: "/upload", icon: Upload },
    ] },
    { label: "Tracking", items: [
      { label: "Submissions", to: "/cheques", icon: FileText },
      { label: "Processing", to: "/cheques?view=processing", icon: Loader, view: "processing" },
    ] },
    { label: "Account", items: [settings] },
  ],
  reviewer: [
    { label: "Workspace", items: [
      { label: "Dashboard", to: "/", icon: LayoutDashboard },
      { label: "Review queue", to: "/review", icon: ClipboardCheck },
      { label: "Returned for revision", to: "/cheques?view=returned", icon: Undo2, view: "returned" },
    ] },
    { label: "Records", items: [
      { label: "Awaiting checker", to: "/cheques?view=awaiting", icon: Hourglass, view: "awaiting" },
      { label: "Processed cheques", to: "/cheques?view=final", icon: CheckCheck, view: "final" },
      { label: "All cheques", to: "/cheques", icon: FileText },
    ] },
    { label: "Account", items: [settings] },
  ],
  checker: [
    { label: "Workspace", items: [
      { label: "Dashboard", to: "/", icon: LayoutDashboard },
      { label: "Pending approvals", to: "/checker", icon: ShieldCheck },
    ] },
    { label: "Records", items: [
      { label: "Checked history", to: "/cheques?view=checked", icon: History, view: "checked" },
      { label: "Decision records", to: "/cheques?view=final", icon: Gavel, view: "final" },
      { label: "All cheques", to: "/cheques", icon: FileText },
    ] },
    { label: "Account", items: [settings] },
  ],
  bank_admin: [
    { label: "Operations", items: [
      { label: "Overview", to: "/", icon: LayoutDashboard },
      { label: "Upload cheque", to: "/upload", icon: Upload },
      { label: "Review queue", to: "/review", icon: ClipboardCheck },
      { label: "Checker queue", to: "/checker", icon: ShieldCheck },
      { label: "All cheques", to: "/cheques", icon: FileText },
    ] },
    { label: "Bank & system", items: [
      { label: "Users", to: "/users", icon: Users },
      { label: "Account checks", to: "/accounts", icon: Landmark },
      { label: "Audit log", to: "/audit", icon: ScrollText },
      { label: "System & models", to: "/system", icon: Cpu },
    ] },
    { label: "Account", items: [settings] },
  ],
  auditor: [
    { label: "Examination", items: [
      { label: "Overview", to: "/", icon: LayoutDashboard },
      { label: "All cheques", to: "/cheques", icon: FileText },
      { label: "Decisions", to: "/cheques?view=final", icon: Gavel, view: "final" },
      { label: "Audit log", to: "/audit", icon: ScrollText },
      { label: "Users", to: "/users", icon: Users },
      { label: "Model registry", to: "/system", icon: Cpu },
    ] },
    { label: "Account", items: [settings] },
  ],
};

/** Page titles for breadcrumbs. */
export const PAGE_TITLE: Record<string, string> = {
  "/": "Dashboard", "/upload": "Upload cheque", "/cheques": "Cheques", "/review": "Review queue", "/checker": "Checker queue",
  "/audit": "Audit log", "/system": "System & models", "/accounts": "Account checks", "/settings": "Profile & settings", "/users": "Users",
};
