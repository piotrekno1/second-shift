/**
 * A confirming button can appear right under the pointer. The second click of a double
 * click then lands on it, and must not count as a yes. A key press has no click count.
 */
export function isDeliberate(event: Pick<MouseEvent, 'detail'>): boolean {
  return event.detail < 2
}
