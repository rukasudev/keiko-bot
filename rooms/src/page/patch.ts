export function patch(element: Element, html: string): void {
  const next = document.createElement("template");
  next.innerHTML = html;
  sync(element, next.content);
}

function sync(parent: Element, next: ParentNode): void {
  const wanted = new Set([...next.children].map(keyOf).filter(Boolean));
  const keyed = new Map([...parent.children].map((child) => [keyOf(child), child] as const));
  let current = parent.firstChild;
  for (const fresh of [...next.childNodes]) {
    const key = keyOf(fresh);
    const known = key ? keyed.get(key) : undefined;
    keyed.delete(key);
    while (current && !wanted.has(keyOf(current)) && (known || keyOf(current))) current = dropped(current);
    const match = key ? known : current && !keyOf(current) ? current : undefined;
    if (!match || !alike(match, fresh)) parent.insertBefore(fresh, current);
    else {
      if (match === current) current = current.nextSibling;
      else parent.insertBefore(match, current);
      update(match, fresh);
    }
  }
  while (current) current = dropped(current);
}

function update(old: Node, fresh: Node): void {
  if (!(old instanceof Element) || !(fresh instanceof Element)) {
    if (old.nodeValue !== fresh.nodeValue) old.nodeValue = fresh.nodeValue;
    return;
  }
  if (fresh.hasAttribute("data-keep") || old.isEqualNode(fresh)) return;

  for (const { name } of [...old.attributes]) if (!fresh.hasAttribute(name)) old.removeAttribute(name);
  for (const { name, value } of fresh.attributes) if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  sync(old, fresh);
  if (old instanceof HTMLInputElement && fresh instanceof HTMLInputElement) {
    if (fresh.hasAttribute("value") && old.value !== fresh.value) old.value = fresh.value;
    if (old.checked !== fresh.checked) old.checked = fresh.checked;
  }
  if (old instanceof HTMLSelectElement && fresh instanceof HTMLSelectElement && old.value !== fresh.value) old.value = fresh.value;
}

function dropped(node: ChildNode): ChildNode | null {
  const next = node.nextSibling;
  node.remove();
  return next;
}

function alike(old: Node, fresh: Node): boolean {
  if (old.nodeName !== fresh.nodeName) return false;

  return !(old instanceof HTMLImageElement && fresh instanceof HTMLImageElement) || old.getAttribute("src") === fresh.getAttribute("src");
}

function keyOf(node: Node): string {
  return node instanceof Element ? node.getAttribute("data-key") || node.id : "";
}
