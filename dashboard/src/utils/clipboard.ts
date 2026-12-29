// Counts copies from every button.
let latest = 0

// Browsers offer navigator.clipboard only on HTTPS and localhost. On a server opened over
// plain HTTP the older copy command still works, so it is tried second.
// `host` holds the field that command needs. Inside a dialog it must be in the dialog,
// which takes focus back from anything outside it.
// The browser may refuse the first try late. The second is skipped if any button has copied
// something since, or if `isCurrent` says the text is out of date.
export async function copyText(
  text: string,
  host: HTMLElement = document.body,
  isCurrent: () => boolean = () => true,
): Promise<boolean> {
  latest += 1
  const mine = latest
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return mine === latest && isCurrent() && copyWithCommand(text, host)
  }
}

function copyWithCommand(text: string, host: HTMLElement): boolean {
  const focused = document.activeElement as HTMLElement | null
  const field = document.createElement('textarea')
  field.value = text
  field.readOnly = true
  field.style.position = 'fixed'
  field.style.opacity = '0'
  host.append(field)
  try {
    field.focus({ preventScroll: true })
    field.select()
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    field.remove()
    focused?.focus({ preventScroll: true })
  }
}
