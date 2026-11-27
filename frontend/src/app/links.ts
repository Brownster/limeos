/**
 * Cross-page links: the one place that spells them. Pure; unit tested.
 *
 * - One container: `/containers?container=<name>` opens the Containers page
 *   with that container's detail drawer.
 * - One stack: `/stacks#stack-<compose project>` scrolls to and focuses its
 *   card on the Stacks page.
 */
export function containerHref(name: string): string {
  return `/containers?container=${encodeURIComponent(name)}`;
}

/** The id of a stack's card, from its Compose project name. */
export function stackAnchor(project: string): string {
  return `stack-${project.replace(/[^A-Za-z0-9_-]/g, "-")}`;
}

export function stackHref(project: string): string {
  return `/stacks#${stackAnchor(project)}`;
}
