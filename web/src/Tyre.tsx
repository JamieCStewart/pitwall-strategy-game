import { LETTERS } from "./format";

export function Tyre({ compound }: { compound: number }) {
  return <span className={`tyre tyre-${LETTERS[compound]}`}>{LETTERS[compound]}</span>;
}
