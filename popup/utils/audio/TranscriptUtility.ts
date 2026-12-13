// `words` with the spaces they need between what is written before and after the caret.
export function spaced(before: string, words: string, after: string): string {
  const said = words.trim();
  if (!said) return "";
  const lead = !before || /[\s([{"'“‘/]$/.test(before) && !/\w["']$/.test(before) ? "" : " ";
  const trail = !after || /^[\s.,;:!?)\]}"'”’]/.test(after) ? "" : " ";
  return lead + said + trail;
}
