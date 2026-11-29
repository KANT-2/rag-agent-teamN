export function Button({ href, variant = "secondary", size, busy = false, disabled = false,
  type = "button", className = "", children, ...props }) {
  const classes = ["btn", variant !== "secondary" && `btn-${variant}`, size === "small" && "btn-sm", className]
    .filter(Boolean).join(" ");
  if (href != null) return <a className={classes} href={href} {...props}>{children}</a>;
  return <button className={classes} type={type} disabled={disabled || busy} aria-busy={busy || undefined} {...props}>
    {children}
  </button>;
}
