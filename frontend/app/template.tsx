// A template (unlike the layout) re-mounts on every navigation, so each page
// plays a short fade-up as it arrives. The header, sign-in modal and Ask AI
// panel live in the layout and are not re-mounted.
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="page-enter">{children}</div>;
}
