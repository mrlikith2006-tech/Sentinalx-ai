/** Use in shared views and demos where the full identity email is unnecessary. */
export function maskedEmail(email: string | undefined): string {
  if (!email) return "Email unavailable";
  const separator = email.lastIndexOf("@");
  return separator > 0 ? "•••@•••" : "Email withheld";
}

/** Keep text cells literal when opened in spreadsheet software. */
export function spreadsheetCell(
  value: string | number | boolean | null | undefined,
): string {
  let text = String(value ?? "");
  if (
    typeof value === "string" &&
    (/^[\s\uFEFF]*[=+\-@＝＋－＠]/u.test(text) || /^[\t\r\n]/u.test(text))
  ) {
    text = "'" + text;
  }
  return '"' + text.replaceAll('"', '""') + '"';
}
