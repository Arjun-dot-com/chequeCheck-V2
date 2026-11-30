import type { Session } from "../../api";
import UploaderDashboard from "./UploaderDashboard";
import ReceiverDashboard from "./ReceiverDashboard";
import CheckerDashboard from "./CheckerDashboard";
import AdminDashboard from "./AdminDashboard";
import AuditorDashboard from "./AuditorDashboard";

/** The role comes from the authenticated session returned by POST /auth/login — never from a client-side selector. */
export default function Dashboard({ s }: { s: Session }) {
  switch (s.role) {
    case "uploader": return <UploaderDashboard s={s} />;
    case "reviewer": return <ReceiverDashboard s={s} />;
    case "checker": return <CheckerDashboard s={s} />;
    case "bank_admin": return <AdminDashboard s={s} />;
    case "auditor": return <AuditorDashboard s={s} />;
  }
}
