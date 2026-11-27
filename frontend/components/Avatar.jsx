import { avatarColor } from "../lib/format.js";

export function Avatar({ name }) {
  return <span className="nickname-avatar" style={{ background: avatarColor(name) }} aria-hidden="true">{name.slice(0, 1)}</span>;
}
