// Keep these guards scoped to mounted, unsaved captures. No media bytes persist.
export function protectDraftNavigation(win: Window = window, doc: Document = document): () => void {
  const message = 'Leave this page and discard your unsaved recording or photo? Download or save it first to keep it.';
  const click = (event: MouseEvent) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = (event.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
    if (!anchor || anchor.hasAttribute('download') || (anchor.target && anchor.target !== '_self')) return;
    const target = new URL(anchor.href, win.location.href), current = new URL(win.location.href);
    if (target.origin !== current.origin || (target.pathname === current.pathname && target.search === current.search)) return;
    if (!win.confirm(message)) { event.preventDefault(); event.stopImmediatePropagation(); }
  };
  const unload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
  // The Navigation API also covers back/forward when cancellation is supported.
  // Safari's noncancelable popstate cannot reliably stop Next.js navigation.
  const navigation = (win as Window & { navigation?: EventTarget }).navigation;
  const navigate = (event: Event) => {
    const e = event as Event & { navigationType?: string };
    if (e.navigationType === 'traverse' && e.cancelable && !e.defaultPrevented && !win.confirm(message)) e.preventDefault();
  };
  doc.addEventListener('click', click, true);
  win.addEventListener('beforeunload', unload);
  navigation?.addEventListener('navigate', navigate);
  return () => { doc.removeEventListener('click', click, true); win.removeEventListener('beforeunload', unload); navigation?.removeEventListener('navigate', navigate); };
}
