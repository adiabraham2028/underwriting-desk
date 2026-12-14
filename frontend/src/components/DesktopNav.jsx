import { NavLink, Link, useLocation } from "react-router-dom";
import { HardDrive, Building2, Columns2, BookOpenCheck, Sheet } from "lucide-react";
import { productName } from "../api/client";
const links = [
  ["/", "Deals", Building2],
  ["/compare", "Compare", Columns2],
  ["/categories", "Saved categories", BookOpenCheck],
  ["/admin", "Templates", Sheet]
];
export default function DesktopNav() {
  const { pathname } = useLocation();
  return <header className="workspace-header"><nav aria-label="Workspace" className="workspace-nav mx-auto flex max-w-7xl items-stretch gap-4 px-4"><Link to="/" aria-label={productName + " home"} className="workspace-wordmark"><svg viewBox="0 0 34 34" width="32" height="32" fill="none" aria-hidden><path d="M2 30V11L15 4V30M20 30V2L32 9V30" stroke="#92dbc7" strokeWidth="2.5" /><path d="M8.5 30V14M26 30V12" stroke="#92dbc7" strokeWidth="2.5" /></svg><span style={productName === "Underwriting Desk" ? { letterSpacing: "-.02em" } : void 0}>{productName.split(" ")[0]} <small>{productName.split(" ").slice(1).join(" ")}</small></span></Link><div className="workspace-nav-links">{links.map(([path, label, Icon]) => <NavLink
    key={path}
    to={path}
    end={path === "/"}
    className={({ isActive }) => isActive || path === "/" && pathname.startsWith("/deals/") ? "current" : ""}
  ><Icon size={16} aria-hidden />{label}</NavLink>)}</div><NavLink to="/workspace" className="local-link" title="Workspace settings and backup"><HardDrive size={16} /> <span>On this device</span></NavLink></nav></header>;
}
