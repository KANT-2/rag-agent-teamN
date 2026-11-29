import { avatarSwatch } from "../lib/format.js";

export function Avatar({ name }) {
  return <span className="nickname-avatar" data-swatch={avatarSwatch(name)} aria-hidden="true">{name.slice(0, 1)}</span>;
}
